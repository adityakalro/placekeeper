"""Local reading states and conservative automatic sync eligibility."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import math

from placekeeper.storage import private_json

MODES = ('automatic', 'reading', 'not_started', 'finished', 'paused')
LABELS = {'not_started': 'Not started', 'finished': 'Finished', 'paused': 'Paused'}


def listing_aliases(root):
    """Associate a Kindle binding with an existing, unambiguous EPUB listing."""
    readers = root/'reader-books.json'
    profiles = root/'onboarding/ready-profiles.json'
    try:
        reader_entries = json.loads(readers.read_text())['books']
        profile_entries = json.loads(profiles.read_text())['profiles']
    except (OSError, ValueError, KeyError):
        return {}

    reader_keys = defaultdict(set)
    kindle_keys = defaultdict(set)
    for entry in reader_entries:
        reader_keys[entry['sha256']].add('readest:' + entry['id'])
    for entry in profile_entries:
        try:
            raw = Path(entry['path']).read_bytes()
            if sha256(raw).hexdigest() != entry['sha256']:
                continue
            profile = json.loads(raw)
            fingerprint = profile['files']['epub']['sha256']
            kindle_keys[fingerprint].add('kindle:' + profile['document'])
        except (OSError, ValueError, KeyError):
            continue
    return {next(iter(keys)): next(iter(reader_keys[fingerprint]))
            for fingerprint, keys in kindle_keys.items()
            if len(keys) == len(reader_keys[fingerprint]) == 1}


def load(root, aliases=None):
    path = root/'book-status.json'
    books = json.loads(path.read_text()) if path.exists() else {}
    if not books:
        return books
    for kindle, original in (listing_aliases(root) if aliases is None else aliases).items():
        duplicate = books.pop(kindle, None)
        if duplicate is None:
            continue
        prior = books.get(original, {})
        merged = {**duplicate, **prior, 'key': original}
        if prior.get('mode', 'automatic') == 'automatic' and duplicate.get('mode') != 'automatic':
            merged['mode'] = duplicate['mode']
        if prior.get('reading_status', 'unknown') == 'unknown':
            merged['reading_status'] = duplicate.get('reading_status', 'unknown')
        if prior.get('removed') or duplicate.get('removed'):
            merged['removed'] = True
        books[original] = merged
    return books


def save_mode(root, key, mode):
    books = load(root)
    if not isinstance(key, str) or key not in books or mode not in MODES:
        raise ValueError('Choose a known book and a valid reading status.')
    if books[key].get('removed'):
        raise ValueError('Restore this book before changing its status.')
    books[key]['mode'] = mode
    private_json(root/'book-status.json', books)


def save_removed(root, key, removed):
    books = load(root)
    if not isinstance(key, str) or key not in books or type(removed) is not bool:
        raise ValueError('Choose a known book to remove or restore.')
    books[key]['removed'] = removed
    private_json(root/'book-status.json', books)


def automatic_status(positions):
    fractions = [p.fraction for p in positions.values()]
    known = [value for value in fractions if type(value) in (int, float)
             and math.isfinite(value) and 0 <= value <= 1]
    if known and max(known) >= .995:
        return 'finished'
    if known and len(known) == len(fractions) and max(known) <= .001:
        return 'not_started'
    return 'reading'


def skipped(status):
    return {'status': 'paused', 'reading_status': status, 'writes': 0,
            'message': LABELS[status]+'. Progress sync is paused. Choose Reading to resume.'}
