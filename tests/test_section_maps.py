"""Exercise shared sections using synthetic books and real plugin boundaries."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
from contextlib import nullcontext
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from placekeeper.errors import UnsupportedMapping
from placekeeper.mapping.chapters import ChapterMap, _toc_links
from placekeeper.mapping.sections import SectionMap, chapter_key
from placekeeper.mapping.text import TextIndex
from placekeeper.plugins.contracts import Book, Observation, Plugin
from placekeeper.plugins.kindle.store_mapping import StoreMapper
from placekeeper.sync.engine import sync_book
from placekeeper.plugins.kindle.reader import KindleReader
from placekeeper.plugins.libby.aliases import read_aliases, recording_key
from placekeeper.plugins.libby.validation import validate_chapters
from placekeeper.storage import file_sha256, private_json
from placekeeper.sync.planner import plan

EPUB = Path(__file__).parent/'fixtures'/'Placekeeper Progress Test.epub'


class SectionTests(unittest.TestCase):
    def test_section_types_and_numerals(self):
        for label in ('chapter 03', 'Chapter III. Title', 'Chapter Three', '3'):
            self.assertEqual(chapter_key(label), 'chapter 3')
        self.assertEqual(chapter_key('Chapter twenty-one'), 'chapter 21')
        self.assertEqual(chapter_key('Episode #3: Subtitle'), chapter_key('Episode 03'))
        self.assertNotEqual(chapter_key('Part 3'), chapter_key('Chapter 3'))
        self.assertNotEqual(chapter_key('Edition 2.0'), chapter_key('Edition 2'))

    def test_nested_navigation_both_formats(self):
        html = ET.fromstring('<nav><ol><li><span>Volume</span><ol><li><a href="x">Start</a></li></ol></li></ol></nav>')
        ncx = ET.fromstring('<ncx><navPoint><navLabel><text>Volume</text></navLabel><content src="v"/>'
                            '<navPoint><navLabel><text>Start</text></navLabel><content src="x"/></navPoint></navPoint></ncx>')
        for tree, is_html in ((html, True), (ncx, False)):
            self.assertEqual(list(_toc_links(tree, is_html))[-1], ('Start', 'x', ('Volume',)))

    def test_parent_variation_requires_unique_ordered_children(self):
        left = [('Prologue', 0, ('Morning light',)), ('Day #1: Arrival', 10, ('Morning light',)),
                ('Day #2: Departure', 30, ('Morning light',)), ('Prologue', 40, ('Evening',)),
                ('Finale', 60, ('Evening',))]
        right = [('Morning lights - Prologue', 0), ('Morning lights - Day 1', 100),
                 ('Morning lights - Day 2', 300), ('Evening - Prologue', 400), ('Evening - Finale', 600)]
        mapping = SectionMap(left, 70, right, 700)
        self.assertEqual(mapping.summary['matched'], 5)
        self.assertEqual(mapping.convert(405, reverse=True), (40, 'Prologue'))
        self.assertEqual(mapping.convert(20)[0], 200)
        right[1] = ('Morning lights - Other', 100)
        mapping = SectionMap(left, 70, right, 700)
        self.assertEqual(mapping.summary['matched'], 2)
        with self.assertRaises(ValueError):
            mapping.convert(30)

    def test_reordered_parents_rejected_even_if_numbers_match(self):
        left = [('Chapter 1', 0, ('Part I',)), ('Chapter 1', 10, ('Part II',))]
        with self.assertRaises(ValueError):
            SectionMap(left, 20, [('Part II — Chapter One', 0), ('Part I — Chapter One', 25)], 50)

    def test_unmatched_section_keeps_its_own_range(self):
        left = [('Arrival', 0), ('Interlude', 10), ('Departure', 40)]
        right = [('Arrival', 0), ('Bonus', 30), ('Departure', 100)]
        mapping = SectionMap(left, 50, right, 120)
        self.assertEqual(mapping.summary['coverage'], .4)
        self.assertEqual(mapping.summary['unmatched'], ['Interlude'])
        self.assertEqual(mapping.convert(40)[0], 100)
        for value, reverse in [(10, False), (99, True), (120, True)]:
            with self.assertRaises(ValueError):
                mapping.convert(value, reverse=reverse)

    def test_one_sided_gap_does_not_stretch_the_preceding_range(self):
        left = [('Chapter 1', 0), ('Unlisted story', 25), ('Chapter 2', 90)]
        right = [('Chapter 1', 0), ('Chapter 2', 90)]
        sections = SectionMap(left, 100, right, 100)
        for value, reverse in [(80, True), (10, False)]:
            with self.assertRaises(ValueError):
                sections.convert(value, reverse=reverse)
        self.assertEqual(sections.convert(95)[0], 95)

    def test_generic_only_range_is_insufficient_after_gap_checks(self):
        left = [('Prologue', 0), ('Sky', 10), ('Extra', 15)]
        with self.assertRaises(ValueError):
            SectionMap(left, 20, left[:2], 20)

    def test_subtitles_and_parent_prefixes(self):
        left = [('Chapter 1', 0), ('Chapter 2', 10), ('Episode #1: Spring', 20)]
        right = [('Part 1: Chapter One', 0), ('Story - Chapter 2 - Rain', 10), ('Episode 1 — Spring', 20)]
        self.assertEqual(SectionMap(left, 30, right, 30).summary['matched'], 3)

    def test_repeated_or_reordered_names_cannot_create_a_map(self):
        for labels in (['Start', 'Start'], ['Prologue', 'Epilogue'], ['Rain', 'Wind']):
            rows = [(labels[0], 0), (labels[1], 10)]
            with self.assertRaises(ValueError):
                SectionMap(rows, 20, [(labels[1], 0), (labels[0], 10)], 20)

    def test_named_sections_are_validated_and_manual_corrections_are_scoped(self):
        timing = {'duration': 4000, 'chapters': [['Checkpoint 1', 0], ['Station', 1000],
                                                ['Checkpoint 3', 2000], ['Checkpoint 4', 3000]]}
        report = validate_chapters(EPUB, timing)
        self.assertEqual(report['checks'], 9)
        self.assertEqual(report['summary']['other_unmatched'], ['Station'])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            key = recording_key(file_sha256(EPUB), timing)
            private_json(root/'section-aliases'/(key+'.json'), {'Station': 'Checkpoint 2'})
            aliases = read_aliases(root, EPUB, timing)
            self.assertEqual(validate_chapters(EPUB, timing, aliases=aliases)['checks'], 12)
            self.assertEqual(read_aliases(root, EPUB, dict(timing, duration=5000)), {})
            with self.assertRaises(ValueError):
                validate_chapters(EPUB, timing, aliases={'Missing': 'Checkpoint 2'})

    def test_coincident_audio_starts_do_not_hide_a_track(self):
        with patch('placekeeper.mapping.chapters.epub_entries', return_value=[('Start', 0), ('End', 10)]):
            with self.assertRaises(ValueError):
                ChapterMap(None, range(20), {'duration': 30, 'chapters': [('Start', 0), ('Bonus', 0), ('End', 20)]})

    def test_repeated_text_and_cross_section_matches_are_not_authoritative(self):
        refrain = 'z'*200 + 'w' + 'z'*199
        text = 'a'*800 + refrain + 'b'*3600 + refrain + 'c'*800
        edited = text[:1000] + 'x' + text[1001:]
        source, target = TextIndex(text, range(6000)), TextIndex(edited, range(6000))
        # A one-way lookup of the edited passage lands in the second section.
        self.assertEqual(source.unique_match(target, 1000), 5000)
        with self.assertRaises(ValueError):
            source.mutual_match(target, 1000)
        entries = [('Start', 0), ('End', 3000)]
        table = {'toc': [('Start', 1), ('End', 31)], 'locations': 60}
        exact = Mock()
        exact.from_xpointer.return_value = {'kindle_location': 51}
        exact.from_sidecar.return_value = {'kindle_location': 11, 'xpointer': 5000}
        class Coordinates(list):
            def at_or_after(self, value):
                return value
        source.coordinates = Coordinates(range(6000))
        with patch('placekeeper.plugins.kindle.store_mapping.epub_entries', return_value=entries):
            mapper = StoreMapper(None, table, epub_text=source, exact=exact)
        self.assertEqual(mapper.from_xpointer(1000)['sidecar_range'], [1500, 1649])
        self.assertEqual(mapper.from_sidecar(1500)['xpointer'], 1000)

    def test_old_generated_table_keeps_its_labels_when_parser_changes(self):
        entries = [('I', 0), ('Chapter 1', 10), ('Chapter 2', 30)]
        table = {'toc': [('Chapter 1', 5), ('Chapter 2', 15)], 'locations': 24}
        with patch('placekeeper.plugins.kindle.store_mapping.epub_entries', return_value=entries):
            mapper = StoreMapper(None, table, epub_text=SimpleNamespace(coordinates=range(50)),
                                 legacy_document=True)
        self.assertEqual(mapper.convert(20), 10)

    def test_unusable_kindle_sections_leave_other_readers_available(self):
        def broken_map():
            raise UnsupportedMapping('Incompatible sections')
        book = Book('kindle:X', 'Book', 'edition', {'kindle': 'X'}, EPUB, load_mapper=broken_map)
        x4, audio = Mock(), Mock()
        x4.read.return_value = Observation('x', 10)
        x4.equivalent.return_value = False
        audio.read.return_value = Observation(0, 0)
        audio.target.return_value = 5000
        plugins = {k: Plugin(k, k, (), reader=lambda *args, r=r: nullcontext(r))
                   for k, r in [('kindle', None), ('crosspoint', x4), ('libby', audio)]}
        with tempfile.TemporaryDirectory() as folder:
            result = sync_book(Path(folder), book, plugins, dry_run=True)
        self.assertEqual(result['targets'], {'libby': 5000})
        self.assertEqual(result['skipped_readers'], {'kindle': 'Incompatible sections'})

    def test_missing_kindle_target_does_not_block_the_other_pair(self):
        kindle = KindleReader(Mock(), Mock(), 'A', Mock())
        kindle.mapper.epub.coordinates = range(20)
        kindle.mapper.from_xpointer.side_effect = ValueError()
        audio, x4 = Mock(), Mock()
        x4.equivalent.return_value = False
        audio.target.return_value = 509000
        skipped = {}
        _, targets, _ = plan({'crosspoint': x4, 'libby': audio, 'kindle': kindle},
                             {'crosspoint': Observation('x', 10), 'kindle': Observation(1, 2),
                              'libby': Observation(0, 0)}, {}, skipped=skipped)
        self.assertEqual(targets, {'libby': 509000})
        self.assertIn('kindle', skipped)
        with self.assertRaises(UnsupportedMapping):
            kindle.target(10, Observation(1, 2))
