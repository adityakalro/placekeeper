"""CrossPoint authentication and saved reading positions."""
import hashlib
import re
import time
import unicodedata

import httpx

from placekeeper.errors import MissingProgress, ReadFailure, UnsupportedMapping
from placekeeper.plugins.library.optimizer import OPTIMIZED_FILENAME

SERVER = 'https://sync.crosspointreader.com'
DEVICE_ID = 'placekeeper-manual'


def is_own_progress(device_id, device):
    # Existing CrossPoint markers can still carry the previous name.
    return device_id in (DEVICE_ID, 'book-sync-manual') or device in ('Placekeeper', 'Book Sync')


def crosspoint_progress(data, document):
    if data.get('document') != document:
        raise ReadFailure('CrossPoint response identifies a different document')
    xpath = data.get('progress')
    if not isinstance(xpath, str) or not re.fullmatch(
        r'/body/DocFragment\[\d+\]/body(?:/[A-Za-z][A-Za-z0-9_-]*\[\d+\])*(?:/text\(\)\[\d+\]\.\d+|/img\[\d+\])', xpath
    ):
        raise ReadFailure('CrossPoint has no supported text XPointer')
    # Percentage and timestamps are diagnostic only, never position authority.
    return xpath


def metadata_key(title, author):
    def words(value):
        if isinstance(value, str):
            return tuple(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', value).casefold()))
        return ()

    return words(title), tuple(sorted(words(author)))


def document_catalog(get, headers):
    documents = {}
    cursors = set()
    params = {}
    # Keep a broken cursor or unexpectedly large catalog from tying up a job.
    for _ in range(20):
        try:
            page = get('CrossPoint', f'{SERVER}/api/v1/documents', headers=headers, params=params)
        except (MissingProgress, ReadFailure):
            return {}
        items = page.get('items')
        if not isinstance(items, list) or len(items) > 500:
            return {}
        for item in items:
            if not isinstance(item, dict):
                continue
            key = metadata_key(item.get('title'), item.get('author') or item.get('authors'))
            document = item.get('document')
            if all(key) and isinstance(document, str) and re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9._-]{0,63}', document):
                documents.setdefault(key, set()).add(document)
        cursor = page.get('next')
        if not cursor:
            return documents
        if not isinstance(cursor, str) or cursor in cursors:
            return {}
        cursors.add(cursor)
        params = {'cursor': cursor}
    return {}


def binary_document(epub):
    digest = hashlib.md5()
    with epub.open('rb') as stream:
        for offset in (0, *(1024 << (2 * i) for i in range(11))):
            stream.seek(offset)
            block = stream.read(1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def binary_documents(epub):
    """Include the upload's coordinate-preserving X4 variant when present."""
    optimized = epub.with_name(OPTIMIZED_FILENAME)
    originals = (binary_document(epub),)
    if (epub.name == 'book.epub' and epub.parent.parent.name == 'library'
            and re.fullmatch(r'[a-f0-9]{32}', epub.parent.name) and optimized.is_file()):
        return tuple(dict.fromkeys((binary_document(optimized), *originals)))
    return originals


def match_document(catalog, title, author, fallback, epub=None):
    matches = catalog.get(metadata_key(title, author), ())
    if len(matches) == 1:
        return next(iter(matches))
    if len(matches) > 1 and epub is not None:
        try:
            exact = next((key for key in binary_documents(epub) if key in matches), None)
        except OSError:
            exact = None
        if exact in matches:
            return exact
    if len(matches) > 1 and fallback not in matches:
        raise UnsupportedMapping('Several X4 copies match this title and author. Keep one copy or restore the mapped filename, then run Sync Progress on the X4.')
    return fallback


def read_progress(get, headers, document):
    return get('CrossPoint', f'{SERVER}/syncs/progress/{document}', headers=headers)


def write_progress(client, headers, document, xpointer, percentage):
    return client.put(SERVER + '/syncs/progress', headers=headers, json={
        'document': document, 'progress': xpointer, 'percentage': percentage,
        'device': 'Placekeeper', 'device_id': DEVICE_ID})


def authenticate(username, password):
    key = hashlib.md5(password.encode()).hexdigest()
    for attempt in range(3):
        try:
            response = httpx.get(SERVER + '/users/auth', timeout=12, follow_redirects=False,
                                 headers={'x-auth-user': username, 'x-auth-key': key})
            break
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if attempt == 2:
                raise ValueError('Could not reach CrossPoint after retrying. Check the Pi’s connection and try again.') from None
            time.sleep(0.25)
        except httpx.HTTPError:
            raise ValueError('CrossPoint did not finish responding. Try again.') from None
    if response.status_code != 200 or response.json().get('authorized') != 'OK':
        raise ValueError('CrossPoint did not accept that login.')
    return key
