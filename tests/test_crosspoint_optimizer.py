from http.server import ThreadingHTTPServer
import io
from ipaddress import ip_network
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import httpx
from PIL import Image

from placekeeper.mapping.chapters import ChapterMap
from placekeeper.mapping.text import epub_index, epub_position_details
from placekeeper.plugins.contracts import Book
from placekeeper.plugins.crosspoint.client import binary_document, binary_documents
from placekeeper.plugins.crosspoint.reader import reader_session
from placekeeper.plugins.kindle.email_delivery import configure, send_book
from placekeeper.plugins.kindle.loan_discovery import x4_loans
from placekeeper.plugins.library.catalog import feed
from placekeeper.plugins.library.source import LibrarySource
from placekeeper.plugins.library.storage import book_path, save
from placekeeper.storage import private_json
from placekeeper.web.app import Jobs, handler_for
from tests.test_kindle_email import CONFIG

FIXTURE = Path(__file__).parent/'fixtures/Placekeeper Progress Test.epub'
TEST_IMAGE = 'Images/test.png'


class CrossPointOptimizerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def upload(self, *, protected=False):
        image = io.BytesIO()
        Image.effect_noise((900, 1600), 40).convert('RGB').save(image, 'PNG')
        raw = io.BytesIO()
        with ZipFile(FIXTURE) as fixture, ZipFile(raw, 'w') as archive:
            for info in fixture.infolist():
                archive.writestr(info, fixture.read(info))
            archive.writestr(TEST_IMAGE, image.getvalue())
            if protected:
                archive.writestr('META-INF/encryption.xml', '<encryption/>')
        data = raw.getvalue()
        return save(self.root, io.BytesIO(data), len(data)), data

    def test_upload_optimizes_xteink_copy_without_changing_alignment_or_kindle_email(self):
        book, data = self.upload()
        self.assertTrue(book['crosspoint_optimized'])
        original = book_path(self.root, book['id'])
        optimized = book_path(self.root, book['id'], crosspoint=True)
        self.assertEqual(original.read_bytes(), data)
        self.assertLess(optimized.stat().st_size, original.stat().st_size)
        with ZipFile(original) as before, ZipFile(optimized) as after:
            self.assertEqual(before.namelist(), after.namelist())
            for name in before.namelist():
                if name != TEST_IMAGE:
                    self.assertEqual(before.read(name), after.read(name), name)
            with Image.open(io.BytesIO(after.read(TEST_IMAGE))) as resized:
                self.assertEqual(resized.format, 'PNG')
                self.assertLessEqual(resized.width, 480)
                self.assertLessEqual(resized.height, 800)

        catalog = ET.fromstring(feed(self.root))
        self.assertTrue(catalog.find('{*}entry/{*}link').attrib['href'].startswith('/x4-epubs/'))
        source = LibrarySource(self.root)
        self.addCleanup(source.close)
        self.assertEqual(source.download(book, self.root/'unused'), original)

        first = epub_index(original)
        second = epub_index(optimized)
        self.assertEqual(first.text, second.text)
        self.assertEqual(first.coordinates, second.coordinates)
        pointer = first.coordinates[len(first.coordinates)//2]
        self.assertEqual(epub_position_details(original, pointer),
                         epub_position_details(optimized, pointer))
        timing = {'chapters': [(f'Checkpoint {i}', 1000*(i-1)) for i in range(1, 5)],
                  'duration': 4000}
        original_map = ChapterMap(original, first.coordinates, timing)
        optimized_map = ChapterMap(optimized, second.coordinates, timing)
        self.assertEqual(original_map.to_audio(pointer), optimized_map.to_audio(pointer))

        configure(self.root, CONFIG)
        with patch('smtplib.SMTP_SSL') as smtp:
            self.assertEqual(send_book(self.root, book['id'])['status'], 'sent')
            message = smtp.return_value.send_message.call_args.args[0]
            self.assertEqual(next(message.iter_attachments()).get_payload(decode=True), data)

    def test_discovery_and_reader_find_the_optimized_binary_record(self):
        book, _ = self.upload()
        original = book_path(self.root, book['id'])
        optimized = book_path(self.root, book['id'], crosspoint=True)
        optimized_id = binary_document(optimized)
        self.assertNotEqual(optimized_id, binary_document(original))
        self.assertIn(optimized_id, binary_documents(original))
        private_json(self.root/'crosspoint-auth.json', {'username': 'test', 'auth_key': 'test'})
        coordinate = epub_index(original).coordinates[100]

        def respond(request):
            if request.url.path == '/api/v1/documents':
                return httpx.Response(200, json={'items': []})
            if request.url.path == '/syncs/progress/'+optimized_id:
                return httpx.Response(200, json={'document': optimized_id, 'progress': coordinate})
            return httpx.Response(404)

        source = LibrarySource(self.root)
        self.addCleanup(source.close)
        loan = {'title': book['title'], 'firstCreatorName': book['author']}
        with patch('placekeeper.plugins.kindle.loan_discovery.httpx.Client',
                   return_value=httpx.Client(transport=httpx.MockTransport(respond))):
            self.assertEqual(x4_loans(self.root, [book], [loan], source), [book])

        mapped = Book('book', book['title'], book['sha256'], {'crosspoint': 'filename-id'}, original)
        with patch('placekeeper.plugins.crosspoint.reader.httpx.Client',
                   return_value=httpx.Client(transport=httpx.MockTransport(respond))):
            with reader_session(self.root) as reader, reader(self.root, mapped) as session:
                position = session.read({})
                self.assertEqual((position.document, position.anchor), (optimized_id, 100))

    def test_opds_serves_xteink_copy_and_regular_download_serves_original(self):
        book, data = self.upload()
        jobs = Jobs(self.root, plugins={})
        handler = handler_for(jobs, {'localhost'}, [ip_network('127.0.0.0/8')])
        with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def get(path):
                request = Request(f'http://127.0.0.1:{server.server_port}'+path,
                                  headers={'Host': 'localhost'})
                with urlopen(request, timeout=5) as response:
                    return response.read()

            try:
                link = ET.fromstring(get('/opds')).find('{*}entry/{*}link').attrib['href']
                self.assertTrue(link.startswith('/x4-epubs/'))
                optimized = book_path(self.root, book['id'], crosspoint=True)
                self.assertEqual(get(link), optimized.read_bytes())
                self.assertEqual(get(link.replace('/x4-epubs/', '/epubs/')), data)
            finally:
                server.shutdown()
                thread.join()

    def test_protected_epub_does_not_get_a_derivative(self):
        book, data = self.upload(protected=True)
        self.assertFalse(book.get('crosspoint_optimized'))
        self.assertFalse(book_path(self.root, book['id'], crosspoint=True).exists())
        self.assertEqual(book_path(self.root, book['id']).read_bytes(), data)
