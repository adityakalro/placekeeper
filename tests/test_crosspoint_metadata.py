"""Metadata selects a remote record; all progress still uses its original ID."""
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree.ElementTree import fromstring

import httpx

from placekeeper.errors import MissingProgress, UnsupportedMapping
from placekeeper.mapping.text import TextIndex, epub_index, epub_position_details
from placekeeper.plugins.contracts import Book
from placekeeper.plugins.crosspoint.client import binary_document, document_catalog, match_document
from placekeeper.plugins.crosspoint.reader import CrossPointReader, reader_session
from placekeeper.storage import private_json
from placekeeper.sync.engine import execute
from placekeeper.sync.planner import receipt_matches
from tests.test_plugin_engine import Reader

EPUB = Path(__file__).parent/'fixtures/Placekeeper Progress Test.epub'
TITLE = 'Placekeeper Progress Test'


class MetadataCatalogTests(unittest.TestCase):
    def test_unique_metadata_ignores_filename_and_normalizes_author_order(self):
        def get(*args, **kwargs):
            return {'items': [{'title': 'Speaking Bones', 'authors': 'Liu, Ken',
                               'filename': 'renamed-file.epub', 'document': 'remote-id'}]}
        catalog = document_catalog(get, {})
        self.assertEqual(match_document(catalog, 'SPEAKING BONES', 'Ken Liu', 'old-id'), 'remote-id')
        self.assertEqual(match_document(catalog, 'Speaking Bones', 'Another Author', 'old-id'), 'old-id')

    def test_unsupported_or_invalid_catalog_preserves_filename_binding(self):
        def unavailable(*args, **kwargs):
            raise MissingProgress('Older server')
        for get in (unavailable, lambda *a, **kw: {}, lambda *a, **kw: {'items': 'invalid'}):
            with self.subTest(get=get):
                self.assertEqual(match_document(document_catalog(get, {}), TITLE, 'Placekeeper', 'filename-id'), 'filename-id')

    def test_pagination_is_complete_and_bounded(self):
        calls = []
        def get(*args, params, **kwargs):
            calls.append(params)
            if not params:
                return {'items': [], 'next': 'two'}
            return {'items': [{'title': TITLE, 'author': 'Placekeeper', 'document': 'page-two'}]}
        self.assertEqual(match_document(document_catalog(get, {}), TITLE, 'Placekeeper', 'old'), 'page-two')
        self.assertEqual(calls, [{}, {'cursor': 'two'}])
        calls.clear()
        def endless(*args, **kwargs):
            calls.append(1)
            return {'items': [], 'next': str(len(calls))}
        self.assertEqual(document_catalog(endless, {}), {})
        self.assertEqual(len(calls), 20)

    def test_unknown_duplicate_is_reported_without_guessing(self):
        catalog = document_catalog(lambda *a, **kw: {'items': [
            {'title': TITLE, 'author': 'Placekeeper', 'document': name}
            for name in ('first-copy', 'second-copy')]}, {})
        with self.assertRaisesRegex(UnsupportedMapping, 'Several X4 copies'):
            match_document(catalog, TITLE, 'Placekeeper', 'unknown-filename', EPUB)
        self.assertEqual(match_document(catalog, TITLE, 'Placekeeper', 'first-copy'), 'first-copy')


class MetadataReaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        private_json(self.root/'crosspoint-auth.json', {'username': 'test', 'auth_key': 'private'})
        self.coordinates = epub_index(EPUB).coordinates
        self.book = Book('test', TITLE, 'edition', {'crosspoint': 'old-filename-id'}, EPUB)
        self.book.coordinates = self.coordinates

    @contextmanager
    def remote(self, *, catalog=True, document='renamed-id', start=100):
        saved = {'position': self.coordinates[start], 'catalog_reads': 0, 'writes': [], 'reads': []}
        def respond(request):
            self.assertEqual(request.url.host, 'sync.crosspointreader.com')
            if request.url.path == '/api/v1/documents':
                saved['catalog_reads'] += 1
                return httpx.Response(200, json={'items': [
                    {'title': TITLE, 'author': 'Placekeeper', 'filename': 'anything.epub',
                     'document': document}]}) if catalog else httpx.Response(404)
            if request.method == 'PUT':
                value = json.loads(request.content)
                expected = binary_document(EPUB) if 'sleep' in saved else document
                self.assertEqual(value['document'], expected)
                saved['writes'].append(value)
                if 'sleep' in saved:
                    saved['content_position'] = value['progress']
                else:
                    saved['position'] = value['progress']
                return httpx.Response(200, json={'document': document})
            if request.url.path == '/syncs/progress/'+binary_document(EPUB) and document != binary_document(EPUB):
                if 'sleep' in saved:
                    return httpx.Response(200, json={'document': binary_document(EPUB),
                        'progress': saved.get('content_position', 'crosspoint-autopush'), 'percentage': saved['sleep'],
                        'timestamp': 2000000000})
                return httpx.Response(404)
            if request.url.path == '/syncs/progress/old-filename-id' and document != 'old-filename-id':
                if 'filename_position' not in saved:
                    return httpx.Response(404)
                return httpx.Response(200, json={'document': 'old-filename-id',
                    'progress': saved['filename_position'], 'timestamp': 1234567890})
            self.assertEqual(request.url.path, '/syncs/progress/'+document)
            saved['reads'].append(document)
            return httpx.Response(200, json={'document': document, 'progress': saved['position'],
                                           'percentage': saved.get('percentage'),
                                           'device': 'CrossPoint', 'timestamp': saved.get('stamp', 1234567890)})
        client = httpx.Client(transport=httpx.MockTransport(respond))
        with patch('placekeeper.plugins.crosspoint.reader.httpx.Client', return_value=client):
            yield saved

    def test_image_position_resolves_to_the_first_text_after_the_image(self):
        prefix = '/body/DocFragment[1]/body'
        image = prefix + '/div[1]/img[1]'
        before = prefix + '/p[1]/text()[1]'
        after = prefix + '/p[2]/text()[1]'
        coordinates = TextIndex.make([
            ('Before', lambda offset: f'{before}.{offset}'),
            ('After', lambda offset: f'{after}.{offset}'),
        ]).coordinates
        markup = fromstring('<body><p>Before</p><div><img /></div><p>After</p></body>')
        with httpx.Client() as client:
            reader = CrossPointReader(client, {}, 'book', EPUB, coordinates)
            with patch('placekeeper.plugins.crosspoint.reader.package',
                       return_value=(None, None, None, ['chapter'])), patch(
                       'placekeeper.plugins.crosspoint.reader.body', return_value=markup):
                position = reader.observation({'document': 'book', 'progress': image}, 'book')
                self.assertEqual(position.native, image)
                self.assertEqual(coordinates[position.anchor], after + '.0')
                with self.assertRaises(UnsupportedMapping):
                    reader.observation({'document': 'book', 'progress': image[:-2] + '2]'}, 'book')

    def test_content_record_used_for_reads_and_writes(self):
        with self.remote(start=200) as remote, reader_session(self.root) as factory, factory(self.root, self.book) as x4:
            kindle, readest = Reader(100), Reader(100)
            readers = {'crosspoint': x4, 'kindle': kindle, 'readest': readest}
            state = {'receipts': {}}
            journal = self.root/'journal.json'
            remote['sleep'] = epub_position_details(EPUB, self.coordinates[800])['percentage']
            result = execute(readers, state, journal)
            self.assertEqual(result['outcomes'], {'kindle': 'verified', 'readest': 'verified'})
            self.assertAlmostEqual(kindle.position, 800, delta=2)
            self.assertEqual(kindle.position, readest.position)
            self.assertFalse(remote['writes'])
            remote['sleep'] = epub_position_details(EPUB, self.coordinates[400])['percentage']
            self.assertAlmostEqual(x4.read({}).anchor, 400, delta=2)
            kindle.position = 900
            result = execute(readers, state, journal)
            self.assertEqual(result['outcomes']['crosspoint'], 'verified')
            self.assertEqual(len(remote['writes']), 1)
            self.assertEqual(remote['writes'][0]['document'], binary_document(EPUB))
            self.assertEqual(remote['writes'][0]['progress'], self.coordinates[900])
            self.assertEqual(remote['position'], self.coordinates[200])

    def test_filename_can_supply_progress_even_with_content_and_metadata_records(self):
        with self.remote(start=200) as remote, reader_session(self.root) as factory:
            remote['sleep'] = 0
            remote['filename_position'] = self.coordinates[800]
            with factory(self.root, self.book) as x4:
                kindle = Reader(100)
                result = execute({'crosspoint': x4, 'kindle': kindle},
                                 {'receipts': {}}, self.root/'journal.json')
                self.assertEqual(result['outcomes'], {'kindle': 'verified'})
                self.assertEqual(kindle.position, 800)

    def test_sleep_upload_advances_two_readers_and_late_upload_cannot_rewind_them(self):
        kindle, readest = Reader(100), Reader(200)
        journal = self.root/'journal.json'
        fraction = epub_position_details(EPUB, self.coordinates[800])['percentage']
        with self.remote() as remote, reader_session(self.root) as factory, factory(self.root, self.book) as x4:
            remote.update(position='crosspoint-autopush', percentage=round(fraction, 4))
            readers = {'crosspoint': x4, 'kindle': kindle, 'readest': readest}
            result = execute(readers, {'receipts': {}}, journal)
            self.assertEqual(result['source'], 'crosspoint')
            self.assertEqual(result['outcomes'], {'kindle': 'verified', 'readest': 'verified'})
            anchor = kindle.position
            self.assertAlmostEqual(anchor, 800, delta=3)
            self.assertEqual(readest.position, anchor)
            self.assertEqual(remote['writes'], [])

            # An older sleep session arrives last, with a newer server timestamp.
            remote.update(percentage=0, stamp=1234567999)
            result = execute(readers, json.loads(journal.read_text()), journal)
            self.assertEqual(result['status'], 'in_sync')
            self.assertEqual(result['writes'], 0)
            self.assertEqual((kindle.writes, readest.writes), ([anchor], [anchor]))

    def test_invalid_sleep_percentage_skips_only_x4(self):
        with self.remote() as remote, reader_session(self.root) as factory, factory(self.root, self.book) as x4:
            remote.update(position='crosspoint-autopush', percentage=42)
            result = execute({'crosspoint': x4, 'kindle': Reader(800), 'readest': Reader(200)},
                             {'receipts': {}}, self.root/'journal.json')
            self.assertIn('crosspoint', result['skipped_readers'])
            self.assertEqual(result['outcomes'], {'readest': 'verified'})

    def test_renamed_file_syncs_both_directions_with_the_same_metadata_id(self):
        for source in ('x4', 'kindle'):
            with self.subTest(source=source), self.remote(start=800 if source == 'x4' else 100) as remote:
                other = Reader(100 if source == 'x4' else 800)
                with reader_session(self.root) as factory, factory(self.root, self.book) as x4:
                    preview = execute({'crosspoint': x4, 'kindle': other}, {'receipts': {}}, self.root/'preview.json', True)
                    self.assertEqual(preview['status'], 'preview')
                    self.assertEqual(remote['writes'], [])
                    self.assertEqual(other.writes, [])
                    self.assertFalse((self.root/'preview.json').exists())
                    result = execute({'crosspoint': x4, 'kindle': other}, {'receipts': {}}, self.root/'journal.json')
                self.assertEqual(result['status'], 'synced')
                self.assertEqual(result['writes'], 1)
                self.assertEqual(remote['catalog_reads'], 1)
                if source == 'kindle':
                    saved = json.loads((self.root/'journal.json').read_text())
                    self.assertEqual(saved['receipts']['crosspoint']['document'], 'renamed-id')
                    self.assertEqual(remote['writes'][0]['progress'], self.coordinates[800])
                else:
                    self.assertEqual(other.position, 800)

    def test_old_server_still_syncs_using_filename_id(self):
        with self.remote(catalog=False, document='old-filename-id') as remote:
            with reader_session(self.root) as factory, factory(self.root, self.book) as x4:
                result = execute({'crosspoint': x4, 'kindle': Reader(800)}, {'receipts': {}}, self.root/'journal.json')
            self.assertEqual(result['status'], 'synced')
            self.assertEqual(remote['writes'][0]['document'], 'old-filename-id')

    def test_catalog_is_fetched_once_per_job_not_once_per_book(self):
        with self.remote() as remote, reader_session(self.root) as factory:
            for _ in range(2):
                with factory(self.root, self.book) as reader:
                    self.assertEqual(reader.read({}).document, 'renamed-id')
            self.assertEqual(remote['catalog_reads'], 1)

    def test_pending_write_keeps_its_original_document_without_rematching(self):
        for before in ({'position': 'before', 'document': 'pending-id'}, {'position': 'before'}):
            expected = before.get('document', 'old-filename-id')
            with self.subTest(before=before), self.remote(document=expected) as remote:
                with reader_session(self.root) as factory, factory(self.root, self.book) as reader:
                    observation = reader.read({'pending': {'before': before}})
                    self.assertEqual(observation.document, expected)
                    self.assertEqual(remote['catalog_reads'], 0)
                    # The new metadata match cannot redirect readback mid-job.
                    self.assertEqual(reader.read({}).document, expected)
                    self.assertFalse(receipt_matches(observation, {'position': observation.native,
                        'stamp': observation.stamp, 'document': 'different-copy'}))

    def test_one_ambiguous_book_does_not_stop_discovery_of_other_books(self):
        from placekeeper.plugins.kindle.loan_discovery import x4_loans
        books = [{'id': title, 'title': title, 'author': 'Author'} for title in ('Ambiguous', 'Unique')]
        loans = [{'title': book['title'], 'firstCreatorName': 'Author'} for book in books]
        reads = []
        def respond(request):
            if request.url.path == '/api/v1/documents':
                return httpx.Response(200, json={'items': [
                    {'title': 'Ambiguous', 'author': 'Author', 'document': 'copy-one'},
                    {'title': 'Ambiguous', 'author': 'Author', 'document': 'copy-two'},
                    {'title': 'Unique', 'author': 'Author', 'document': 'unique-id'}]})
            reads.append(request.url.path)
            return httpx.Response(200, json={'document': 'unique-id', 'progress': 'saved'})
        client = httpx.Client(transport=httpx.MockTransport(respond))
        with patch('placekeeper.plugins.kindle.loan_discovery.httpx.Client', return_value=client):
            self.assertEqual(x4_loans(self.root, books, loans, None), [books[1]])
        self.assertEqual(reads, ['/syncs/progress/unique-id'])


if __name__ == '__main__':
    unittest.main()
