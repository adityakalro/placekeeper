"""CrossPoint progress in the verified EPUB's text coordinates."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from functools import cache
import json
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

import httpx

from placekeeper.errors import MissingProgress, UnsupportedMapping
from placekeeper.mapping.epub import body, package, text_runs
from placekeeper.mapping.text import anchor_from_percentage, epub_position_details
from placekeeper.plugins.contracts import Observation
from placekeeper.plugins.transport import check_write, json_reader
from placekeeper.plugins.library.storage import epub_title_author
from .client import (binary_documents, crosspoint_progress, document_catalog, is_own_progress,
                     match_document, read_progress, write_progress)


def image_anchor(epub, coordinates, image):
    """Resolve a verified image to the first indexed text after it."""
    fragment = int(image.split('[', 1)[1].split(']', 1)[0])
    found = False
    with ZipFile(epub) as archive:
        _, _, _, files = package(archive)
        for index in range(max(1, fragment), len(files) + 1):
            if index != fragment and not found:
                break
            prefix = f'/body/DocFragment[{index}]/body'
            for path, text in text_runs(body(archive, files[index - 1]), prefix, marker=image):
                if text is None:
                    found = True
                elif found and path in coordinates.nodes:
                    return coordinates.nodes[path][0]
    raise UnsupportedMapping('X4 image position has no following text in the verified EPUB.')


class CrossPointReader:
    parallel_reads = True

    def __init__(self, client, headers, document, epub, coordinates, pool=None):
        self.client, self.headers, self.document = client, headers, document
        self.epub, self.coordinates = epub, coordinates
        self.content_documents = binary_documents(epub)
        self.resolve_document = None
        self.documents = (document,)
        self.get = json_reader(client, missing_status=404)
        self.pool = pool
        self.ambiguity = None
        self.anchors = {}

    def read(self, hint):
        pending = hint.get('pending')
        if self.resolve_document is not None:
            if pending:
                self.documents = (pending['before'].get('document', self.document),)
            else:
                fallback = self.document
                try:
                    metadata_document = self.resolve_document()
                except UnsupportedMapping as error:
                    self.ambiguity = error
                    metadata_document = fallback
                self.documents = tuple(dict.fromkeys(
                    (*self.content_documents, metadata_document, fallback)))
            self.resolve_document = None

        documents = (pending['before'].get('document', self.document),) if pending else self.documents
        positions = []
        unsupported = self.ambiguity
        records = (self.pool.map(self.record, documents) if self.pool is not None and len(documents) > 1
                   else map(self.record, documents))
        for document, data in zip(documents, records):
            if not data:
                continue
            try:
                positions.append(self.observation(data, document))
            except UnsupportedMapping as error:
                unsupported = error
        if not positions:
            if unsupported:
                raise unsupported
            raise MissingProgress('X4 has no saved position for this book.')
        selected = max(positions, key=lambda position: position.anchor)
        self.document = selected.document
        return selected

    def record(self, document):
        try:
            return read_progress(self.get, self.headers, document)
        except MissingProgress:
            return None

    def observation(self, data, document):
        if data.get('document') == document and data.get('progress') == 'crosspoint-autopush':
            fraction = data.get('percentage')
            if type(fraction) not in (float, int) or not 0 <= fraction <= 1:
                raise UnsupportedMapping('X4 Auto-push has an invalid percentage.')
            if not self.coordinates:
                raise UnsupportedMapping('X4 Auto-push requires readable EPUB text.')
            native = f'crosspoint-autopush:{float(fraction)}'
        else:
            native = crosspoint_progress(data, document)
            fraction = None
        cached = self.anchors.get(document)
        if cached is not None and cached[0] == native:
            anchor = cached[1]
        else:
            if fraction is not None:
                anchor = anchor_from_percentage(self.epub, self.coordinates, fraction)
            elif '/text()[' in native:
                anchor = self.coordinates.at_or_after(native)
            else:
                anchor = image_anchor(self.epub, self.coordinates, native)
            self.anchors[document] = native, anchor
        stamp = data.get('timestamp')
        if type(stamp) in (int, float) and stamp >= 100_000_000_000:
            stamp /= 1000
        if type(stamp) not in (int, float) or stamp <= 0:
            stamp = None
        own = is_own_progress(data.get('device_id'), data.get('device'))
        return Observation(native, anchor, stamp, own=own,
                           fraction=anchor/max(1, len(self.coordinates)-1), document=document)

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
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=3))
            return client, headers, pool

        @cache
        def catalog():
            client, headers, _ = connect()
            return document_catalog(json_reader(client, missing_status=404), headers)

        @contextmanager
        def reader(root, book):
            binding = book.bindings.get('crosspoint')
            if not binding or book.epub is None:
                yield None
                return
            coordinates = book.coordinates
            client, headers, pool = connect()
            opened = CrossPointReader(client, headers, binding, book.epub, coordinates, pool)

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
