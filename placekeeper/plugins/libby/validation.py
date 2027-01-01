"""Check audiobook chapter mappings during discovery without changing progress."""
from contextlib import closing
import json
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from placekeeper.errors import MissingProgress, ReadFailure
from placekeeper.mapping.chapters import ChapterMap
from placekeeper.mapping.sections import MAP_VERSION
from placekeeper.mapping.text import epub_index
from placekeeper.storage import digest, file_sha256, private_json
from .client import Libby, elapsed
from .aliases import read_aliases, recording_key


def validate_books(root, profiles):
    results = []
    cache_path = root/'audio-validation.json'
    try:
        cached = json.loads(cache_path.read_text())
        if not isinstance(cached, dict):
            cached = {}
    except (FileNotFoundError, ValueError):
        cached = {}
    with closing(Libby(root/'libby-device.json')) as libby:
        for profile in profiles:
            recording = None
            title = profile.get('title') or profile['x4_filename'].removesuffix('.epub')
            epub = Path(profile['files']['epub']['path'])
            try:
                loan = libby.match(title, epub)
                if loan is None:
                    continue
                player, _, timing = libby.open_player(loan)
                with closing(player):
                    fingerprint = file_sha256(epub)
                    if fingerprint != profile['files']['epub']['sha256']:
                        raise ValueError('EPUB fingerprint changed')
                    recording = recording_key(fingerprint, timing)
                    aliases = read_aliases(root, epub, timing, fingerprint=fingerprint)
                    key = digest({'version': MAP_VERSION, 'recording': recording, 'aliases': aliases})
                    checked = cached.get(key)
                    if not isinstance(checked, dict) or not checked.get('checks'):
                        checked = validate_chapters(epub, timing, aliases=aliases)
                        cached[key] = checked
                        private_json(cache_path, cached)
                status = 'ready'
                summary = dict(checked['summary'])
                try:
                    marker = libby.position(loan)
                    current = elapsed(timing, marker)
                    summary['current_mapped'] = any(a <= current < b for a, b in checked['ranges'])
                except MissingProgress:
                    status = 'open_libby'
                results.append({'title': title, 'status': status, 'chapter_checks': checked['checks'],
                                'libby_sections': summary})
            except (ValueError, BadZipFile, ParseError, StopIteration):
                results.append({'title': title, 'status': 'audio_mapping_required'})
            except (ReadFailure, OSError):
                results.append({'title': title, 'status': 'audio_unavailable'})
            if recording:
                results[-1]['recording'] = recording
            results[-1]['epub_sha256'] = profile['files']['epub']['sha256']
    return results


def validate_chapters(epub, timing, *, aliases=None):
    coordinates = epub_index(epub, include_text=False).coordinates
    mapping = ChapterMap(epub, coordinates, timing, aliases=aliases)
    checked = 0
    for _, first, last, start, end in mapping.rows:
        for tenth in (1, 5, 9):
            sample = start+(end-start)*tenth//10
            pointer, _ = mapping.to_text(sample)
            returned, _ = mapping.to_audio(pointer)
            if not (first <= coordinates.at_or_after(pointer) < last and start <= returned < end):
                raise ValueError('Section round trip failed')
            checked += 1
    return {'checks': checked, 'summary': mapping.sections.summary,
            'ranges': [[start, end] for _, _, _, start, end in mapping.rows]}
