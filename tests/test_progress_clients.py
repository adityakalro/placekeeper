"""Check protocol behavior in the production progress clients."""
import unittest
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, Mock, patch
from xml.etree import ElementTree

import httpx

from placekeeper.errors import ReadFailure
from placekeeper.plugins.crosspoint.client import (
    binary_document, crosspoint_progress, document_catalog, match_document, read_progress,
)
from placekeeper.plugins.kindle.progress import (
    kindle_position, read_sidecar, write_position,
)
from placekeeper.plugins.kindle.reader import KindleReader
from placekeeper.plugins.transport import json_reader
from placekeeper.plugins.libby.client import Libby, elapsed

P1 = '/body/DocFragment[1]/body/p[1]/text()[1].0'


class ProgressClientTests(unittest.TestCase):
    def test_crosspoint_metadata_lookup_preserves_legacy_on_ambiguous_match(self):
        def get(service, url, *, headers, params):
            if not params:
                return {'items': [{'title': 'Speaking Bones', 'author': 'Liu, Ken',
                                   'document': 'legacy'}], 'next': 'page-2'}
            self.assertEqual(params, {'cursor': 'page-2'})
            return {'items': [{'title': 'Speaking Bones', 'author': 'Ken Liu',
                               'document': 'another-copy'}]}

        catalog = document_catalog(get, {})
        self.assertEqual(match_document(catalog, 'Speaking Bones', 'Ken Liu', 'legacy'), 'legacy')
        self.assertEqual(match_document(catalog, 'Speaking Bones', 'Another Author', 'fallback'),
                         'fallback')

        epub = Path(__file__).parent / 'fixtures' / 'Placekeeper Progress Test.epub'
        metadata = {'title': 'Speaking Bones', 'author': 'Ken Liu', 'document': binary_document(epub)}
        def with_exact(service, url, *, headers, params):
            return {'items': [metadata, {'title': 'Speaking Bones', 'author': 'Ken Liu',
                                         'document': 'legacy'}]}

        catalog = document_catalog(with_exact, {})
        self.assertEqual(match_document(catalog, 'Speaking Bones', 'Ken Liu', 'legacy', epub),
                         metadata['document'])

    def test_libby_rejects_malformed_data_without_exposing_the_response(self):
        for payload in (b'not JSON: private content',b'[]'):
            with tempfile.TemporaryDirectory() as directory:
                libby=Libby(Path(directory)/'device.json')
                libby.state={'identity':'test'}
                libby.client.close()
                libby.client=httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(200,content=payload)))
                try:
                    with self.assertRaisesRegex(ReadFailure,'^Libby returned invalid data.$'):
                        libby.get('/chip/sync')
                finally:libby.close()

    def test_libby_accepts_final_completion_but_rejects_ambiguous_positions(self):
        timing={'parts':[{'spine':0,'start':0,'duration':1000},
                         {'spine':1,'start':1000,'duration':2000}],'duration':3000}
        self.assertEqual(elapsed(timing,{'spinePosition':1,'componentMilliseconds':2000}),3000)
        for marker in ({'spinePosition':0,'componentMilliseconds':1000},
                       {'spinePosition':9,'componentMilliseconds':0},
                       {'spinePosition':1,'componentMilliseconds':True},
                       {'spinePosition':1,'componentMilliseconds':float('nan')},None):
            with self.assertRaises(ReadFailure):elapsed(timing,marker)

    def test_wrong_book_and_missing_progress_fail_closed(self):
        with self.assertRaises(ReadFailure):
            kindle_position({'payload': {'key': 'wrong', 'type': 'PDOC'}}, 'book')
        with self.assertRaises(ReadFailure):
            kindle_position({'payload': {'key': 'book', 'type': 'PDOC', 'records': []}}, 'book')
        with self.assertRaises(ReadFailure):
            crosspoint_progress({'document': 'wrong', 'progress': P1}, 'book')
        with self.assertRaises(ReadFailure):
            crosspoint_progress({'document': 'book', 'progress': '23%'}, 'book')
        for payload in (None, [], {'key': 'book', 'type': 'PDOC', 'records': [None]}):
            with self.assertRaises(ReadFailure):
                kindle_position({'payload': payload}, 'book')

    def test_reads_use_get_and_keep_credentials_with_their_service(self):
        def respond(request):
            self.assertEqual(request.method, 'GET')
            if request.url.host == 'cde-ta-g7g.amazon.com':
                self.assertEqual(request.url.params['key'], 'KINDLEBOOK')
                self.assertNotIn('x-auth-key', request.headers)
                return httpx.Response(200, json={'payload': {'key': 'KINDLEBOOK', 'type': 'PDOC',
                                      'records': [{'type': 'kindle.lpr', 'location': '320'}]}})
            self.assertEqual(request.url.host, 'sync.crosspointreader.com')
            self.assertEqual(request.url.path, '/syncs/progress/cp-book')
            self.assertEqual(request.headers['x-auth-key'], 'secret-hash')
            return httpx.Response(200, json={'document': 'cp-book', 'progress': P1, 'timestamp': 1})
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            get = json_reader(client)
            self.assertEqual(kindle_position(read_sidecar(get, None, 'KINDLEBOOK'), 'KINDLEBOOK'), 320)
            data = read_progress(get, {'x-auth-key': 'secret-hash'}, 'cp-book')
            self.assertEqual(crosspoint_progress(data, 'cp-book'), P1)

    def test_transient_read_error_retries_and_http_error_omits_response(self):
        requests = []
        def respond(request):
            requests.append(request.method)
            if len(requests) == 1:
                raise httpx.ConnectError('DNS busy')
            return httpx.Response(401, text='sensitive body')
        with httpx.Client(transport=httpx.MockTransport(respond)) as client, \
                patch('placekeeper.plugins.transport.time.sleep'):
            with self.assertRaisesRegex(ReadFailure, r'^Kindle read failed: HTTP 401\.$'):
                read_sidecar(json_reader(client), None, 'book')
        self.assertEqual(requests, ['GET', 'GET'])

    def test_kindle_store_position_works_without_timestamp_and_recognizes_pending_write(self):
        mapper = Mock()
        mapper.epub.coordinates = MagicMock()
        mapper.epub.coordinates.__len__.return_value = 100
        mapper.from_sidecar.return_value = {'xpointer': P1}
        mapper.epub.coordinates.at_or_after.return_value = 1
        reader = KindleReader(Mock(), None, 'book', mapper, 'EBOK')
        sidecar = {'payload': {'key': 'book', 'type': 'EBOK',
                               'records': [{'type': 'kindle.lpr', 'location': 449}]}}
        with patch('placekeeper.plugins.kindle.reader.read_sidecar', return_value=sidecar):
            hint = {'receipt': None, 'pending': {'target': 449, 'stamp': 5000}}
            result = reader.read(hint)
            self.assertTrue(result.own)
            self.assertEqual(result.stamp, 5000)
            sidecar['payload']['records'][0]['location'] = 600
            result = reader.read(hint)
            self.assertFalse(result.own)
            self.assertEqual(result.native, 600)
            self.assertIsNone(result.stamp)

    def test_kindle_write_only_updates_last_read(self):
        def respond(request):
            self.assertEqual(request.method, 'POST')
            book = ElementTree.fromstring(request.content).find('book')
            self.assertEqual(book.attrib['key'], 'KINDLEBOOK')
            self.assertEqual(book.attrib['guid'], 'test-guid')
            self.assertEqual([entry.tag for entry in book], ['last_read'])
            self.assertEqual(book.find('last_read').attrib['begin'], '299')
            return httpx.Response(200)
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            write_position(client, None, 'KINDLEBOOK', 'test-guid', 299)
