"""Optional manual heading corrections for one EPUB and one recording."""
import json

from placekeeper.storage import digest, file_sha256


def recording_key(fingerprint, timing):
    return digest({'epub': fingerprint, 'chapters': timing['chapters'], 'duration': timing['duration']})


def read_aliases(root, epub, timing, *, fingerprint=None):
    folder = root/'section-aliases'
    if not folder.is_dir():
        return {}
    key = recording_key(fingerprint or file_sha256(epub), timing)
    path = folder/(key+'.json')
    if not path.exists():
        return {}
    labels = json.loads(path.read_text())
    if not isinstance(labels, dict) or not all(isinstance(v, str) and v.strip() for v in labels.values()):
        raise ValueError('Invalid section labels')
    return labels
