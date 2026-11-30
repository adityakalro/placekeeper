"""CrossPoint progress in the verified EPUB's text coordinates."""
from contextlib import ExitStack, contextmanager
from functools import cache
import json
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

import httpx

from placekeeper.errors import MissingProgress
from placekeeper.mapping.text import epub_position_details
from placekeeper.plugins.contracts import Observation
from placekeeper.plugins.transport import check_write, json_reader
from placekeeper.plugins.library.storage import epub_title_author
from .client import (crosspoint_progress, document_catalog, is_own_progress,
                     match_document, read_progress, write_progress)


class CrossPointReader:
    parallel_reads = True

    def __init__(self, client, headers, document, epub, coordinates):
        self.client, self.headers, self.document = client, headers, document
        self.epub, self.coordinates = epub, coordinates
        self.resolve_document = None
        self.get = json_reader(client, missing_status=404)

    def read(self, hint):
        if self.resolve_document is not None:
            pending = hint.get('pending')
            if pending:
                self.document = pending['before'].get('document', self.document)
            else:
                self.document = self.resolve_document()
            self.resolve_document = None
        data = read_progress(self.get, self.headers, self.document)
        if not data:
            raise MissingProgress('X4 has no saved position for this book.')
        native = crosspoint_progress(data, self.document)
        stamp = data.get('timestamp')
        if type(stamp) in (int, float) and stamp >= 100_000_000_000:
            stamp /= 1000
        if type(stamp) not in (int, float) or stamp <= 0:
            stamp = None
        own = is_own_progress(data.get('device_id'), data.get('device'))
        anchor = self.coordinates.at_or_after(native)
        return Observation(native, anchor, stamp, own=own,
                           fraction=anchor/max(1, len(self.coordinates)-1), document=self.document)

    def equivalent(self, first, second):
        return first == second

    def target(self, anchor, current):
        return self.coordinates[anchor]

    def write(self, target):
        percentage = epub_position_details(self.epub, target)['percentage']
        check_write(write_progress(self.client, self.headers, self.document, target, percentage), 'X4')


@contextmanager
def reader_session(root):
    with ExitStack() as stack:
        @cache
        def connect():
            credentials = json.loads((root/'crosspoint-auth.json').read_text())
            headers = {'x-auth-user': credentials['username'], 'x-auth-key': credentials['auth_key']}
            client = stack.enter_context(httpx.Client(timeout=20, follow_redirects=False))
            return client, headers

        @cache
        def catalog():
            client, headers = connect()
            return document_catalog(json_reader(client, missing_status=404), headers)

        @contextmanager
        def reader(root, book):
            binding = book.bindings.get('crosspoint')
            if not binding or book.epub is None:
                yield None
                return
            coordinates = book.coordinates
            client, headers = connect()
            opened = CrossPointReader(client, headers, binding, book.epub, coordinates)

            def resolve():
                try:
                    with ZipFile(book.epub) as archive:
                        title, author = epub_title_author(archive)
                except (BadZipFile, KeyError, OSError, ParseError, StopIteration, ValueError):
                    return binding
                return match_document(catalog(), title, author, binding, book.epub) if title and author else binding

            opened.resolve_document = resolve
            yield opened

        yield reader


@contextmanager
def open_reader(root, book):
    with reader_session(root) as reader, reader(root, book) as opened:
        yield opened
