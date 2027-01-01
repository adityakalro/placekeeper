import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from placekeeper.mapping.chapters import ChapterMap
from placekeeper.mapping.text import epub_index
from placekeeper.plugins.kindle.store_mapping import StoreMapper


class ChapterMappingTests(unittest.TestCase):
    def test_kindle_chapter_numbers_can_restart_in_a_collection(self):
        chapters = [('Chapter One', 0), ('Chapter Two', 10),
                    ('Chapter One', 20), ('Chapter Two', 30)]
        table = {'locations': 40, 'toc': [(label, position + 1) for label, position in chapters]}
        index = SimpleNamespace(coordinates=range(40))
        with patch('placekeeper.plugins.kindle.store_mapping.epub_entries', return_value=chapters):
            mapper = StoreMapper(None, table, epub_text=index)
            self.assertEqual(mapper.convert(5), 6)
            self.assertEqual(mapper.convert(25), 26)
            self.assertEqual(mapper.convert(26, reverse=True), 25)
            table['toc'][2] = ('Chapter Three', 21)
            with self.assertRaises(ValueError):
                StoreMapper(None, table, epub_text=index)

    def test_libby_collection_uses_each_repeated_chapter_in_order(self):
        chapters = [('Chapter One', 0), ('Chapter Two', 10),
                    ('Chapter One', 20), ('Chapter Two', 30)]
        timing = {'chapters': [('Story A - Chapter 1', 0), ('Story A - Chapter 2', 100),
                               ('Story B - Chapter 1', 200), ('Story B - Chapter 1 (00:05)', 250),
                               ('Story B - Chapter 2', 300)], 'duration': 400}
        with patch('placekeeper.mapping.chapters.epub_entries', return_value=chapters):
            mapping = ChapterMap(None, range(40), timing)
            self.assertEqual(mapping.to_text(250)[0], 25)
            timing['chapters'][3] = ('Story C - Chapter 1 (00:05)', 250)
            with self.assertRaises(ValueError):
                ChapterMap(None, range(40), timing)

    def test_anchor_boundaries_continuations_and_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'book.epub'
            with ZipFile(path, 'w') as book:
                book.writestr('META-INF/container.xml', '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
                book.writestr('book.opf', '<package><manifest><item id="toc" href="toc.ncx"/><item id="body" href="book.xhtml"/></manifest><spine toc="toc"><itemref idref="body"/></spine></package>')
                book.writestr('toc.ncx', '<ncx><navMap><navPoint><navLabel><text>Chapter One: Start</text></navLabel><content src="book.xhtml#one"/></navPoint><navPoint><navLabel><text>Chapter Two: End</text></navLabel><content src="book.xhtml#two"/></navPoint></navMap></ncx>')
                book.writestr('book.xhtml', '<html><body><section id="one"><p>abcdefghij</p></section><section id="two"><p>klmnopqrst</p></section></body></html>')
            index = epub_index(path)
            timing = {'chapters': [['Part 1 - Chapter 1', 0], ['Part 1 - Chapter 1 (00:00)', 5000],
                                   ['Part 1 - Chapter 2', 10000]], 'duration': 20000}
            mapping = ChapterMap(path, index.coordinates, timing)
            pointer, _ = mapping.to_text(15000)
            self.assertEqual(mapping.to_audio(pointer)[0], 15000)
            self.assertEqual(mapping.to_audio(index.coordinates[0])[0], 0)
            self.assertEqual(mapping.to_audio(index.coordinates[10])[0], 10000)
            self.assertEqual(mapping.to_text(5000)[0], index.coordinates[5])
            with self.assertRaises(ValueError):
                mapping.to_text(20000)
            timing['chapters'] = [['One', 0], ['One (00:04:41)', 5000],
                                  ['One (00:00)', 7000], ['Two', 10000]]
            mapping = ChapterMap(path, index.coordinates, timing)
            self.assertEqual(mapping.to_text(5000)[0], index.coordinates[5])
            self.assertEqual(mapping.to_audio(index.coordinates[10])[0], 10000)
            timing['chapters'][-1][0] = 'Three'
            with self.assertRaises(ValueError):
                ChapterMap(path, index.coordinates, timing)


if __name__ == '__main__':
    unittest.main()
