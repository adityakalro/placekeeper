"""Reader pairs can be discovered independently of Kindle mapping."""
from hashlib import md5
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import httpx

from placekeeper.plugins.crosspoint.client import binary_document
from placekeeper.plugins.library.books import books, discover
from placekeeper.plugins.library.storage import delete_upload, save
from placekeeper.storage import private_json


class PairCatalogTests(unittest.TestCase):
    def test_combined_discovery_merges_matching_editions_across_paths(self):
        from placekeeper.sync.job import refresh_libraries
        from placekeeper.plugins.contracts import Plugin
        kindle = [{'title': 'Speaking Bones - Ken Liu', 'status': 'ready', 'kind': 'PDOC', 'epub_sha256': 'a'*64},
                  {'title': 'Speaking Bones', 'status': 'ready', 'chapter_checks': 177, 'epub_sha256': 'a'*64}]
        library = [{'title': 'Speaking Bones', 'status': 'ready', 'services': ['crosspoint', 'libby'],
                    'epub_sha256': fingerprint} for fingerprint in ('a'*64, 'b'*64)]
        plugins = {key: Plugin(key, key, (), discover=Mock(return_value={'matches': rows}))
                   for key, rows in [('kindle', kindle), ('library', library)]}
        for ordered in (plugins, dict(reversed(plugins.items()))):
            rows = refresh_libraries(None, ordered)['matches']
            self.assertEqual(len(rows), 2)
            self.assertEqual(next(row for row in rows if row['epub_sha256'] == 'a'*64),
                             {**library[0], 'chapter_checks': 177, 'kind': 'PDOC'})

    def test_find_books_with_sleep_only_or_both_ids(self):
        epub = Path(__file__).parent/'fixtures/Placekeeper Progress Test.epub'
        secondary = binary_document(epub)
        for both in (False, True):
            with self.subTest(both=both), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with epub.open('rb') as stream:
                    record = save(root, stream, epub.stat().st_size)
                primary = md5(record['filename'].encode()).hexdigest()
                self.assertNotEqual(primary, secondary)
                private_json(root/'crosspoint-auth.json', {'username': 'test', 'auth_key': 'test'})
                loan = {'title': record['title'], 'firstCreatorName': record['author']}
                reads = []

                def respond(request):
                    self.assertEqual(request.method, 'GET')
                    if request.url.path == '/api/v1/documents':
                        return httpx.Response(200, json={'items': []})
                    key = request.url.path.split('/')[-1]
                    reads.append(key)
                    if key == secondary:
                        return httpx.Response(200, json={'document': key,
                            'progress': 'crosspoint-autopush', 'percentage': 0.27})
                    self.assertEqual(key, primary)
                    if both:
                        return httpx.Response(200, json={'document': key, 'progress': 'saved'})
                    return httpx.Response(404)

                client = httpx.Client(transport=httpx.MockTransport(respond))
                with patch('placekeeper.plugins.kindle.loan_discovery.active_loans', return_value=[loan]), \
                        patch('placekeeper.plugins.kindle.loan_discovery.httpx.Client', return_value=client):
                    report = discover(root, {'library', 'libby', 'crosspoint'})
                self.assertEqual([item['title'] for item in report['matches']], [record['title']])
                self.assertEqual([book.bindings['crosspoint'] for book in books(root)], [primary])
                self.assertEqual(reads, [primary] if both else [primary, secondary])

    def test_deleted_upload_is_skipped_but_missing_cached_epub_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            epub = Path(__file__).parent/'fixtures'/'Placekeeper Progress Test.epub'
            with epub.open('rb') as stream:
                upload = save(root, stream, epub.stat().st_size)
            key = upload['id']
            local = {'id': key, 'title': upload['title'], 'sha256': upload['sha256'],
                     'crosspoint': 'test', 'epub': str(root/'library'/key/'book.epub')}
            private_json(root/'reader-books.json', {'books': [local]})
            self.assertEqual(len(list(books(root))), 1)
            delete_upload(root, key)
            self.assertEqual(list(books(root)), [])
            local['epub'] = str(root/'reader-books'/(key+'.epub'))
            private_json(root/'reader-books.json', {'books': [local]})
            self.assertIn('The library EPUB changed', str(next(books(root))))

    def test_x4_libby_pair_is_discovered_without_kindle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            epub = root/'reader-books'/('a'*28+'.epub')
            epub.parent.mkdir()
            epub.write_bytes(b'fixture')
            source = Mock()
            record = {'id': 'a'*28, 'title': 'Sample', 'author': 'Author'}
            source.books.return_value = [record]
            source.download.return_value = epub
            loan = {'id': 'loan', 'title': 'Sample', 'firstCreatorName': 'Author'}
            with patch('placekeeper.plugins.library.source.LibrarySource', return_value=source),                     patch('placekeeper.plugins.kindle.loan_discovery.active_loans', return_value=[loan]),                     patch('placekeeper.plugins.kindle.loan_discovery.x4_loans', return_value=[record]):
                report = discover(root, {'library', 'libby', 'crosspoint'})
                discover(root, {'library', 'libby', 'crosspoint'})
                self.assertEqual(source.download.call_count, 1)
                epub.write_bytes(b'corrupted')
                discover(root, {'library', 'libby', 'crosspoint'})
                self.assertEqual(source.download.call_count, 2)
            self.assertEqual(report['matches'][0]['services'], ['crosspoint', 'libby'])
            discovered = list(books(root))
            self.assertEqual(len(discovered), 1)
            self.assertNotIn('kindle', discovered[0].bindings)
            self.assertIn('crosspoint', discovered[0].bindings)
