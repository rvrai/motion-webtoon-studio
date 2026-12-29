"""EPUB, PDF and text novels become the same clean chapter text, or are refused with a reason."""
import tempfile, unittest, zipfile
from pathlib import Path
from studio import split_story
from book_import import read_book

CONTAINER = '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>'


def epub(path, docs, extra=()):
    items = ''.join(f'<item id="d{i}" href="t%20{i}.xhtml" media-type="application/xhtml+xml"/>' for i in range(len(docs)))
    spine = ''.join(f'<itemref idref="d{i}"/>' for i in range(len(docs)))
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('META-INF/container.xml', CONTAINER)
        z.writestr('OPS/book.opf', f'<package xmlns="http://www.idpf.org/2007/opf"><manifest><item id="nav" href="nav.xhtml" properties="nav" media-type="application/xhtml+xml"/>{items}</manifest><spine><itemref idref="nav"/>{spine}</spine></package>')
        z.writestr('OPS/nav.xhtml', '<html><body><p>Contents list</p></body></html>')
        for i, d in enumerate(docs): z.writestr(f'OPS/t {i}.xhtml', f'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>junk</title><style>p{{}}</style></head><body>{d}</body></html>')
        for name, data in extra: z.writestr(name, data)
    return path


def pdf(path, pages):
    objects = ['<</Type/Catalog/Pages 2 0 R>>', None, '<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>']; kids = []
    for lines in pages:
        stream = 'BT /F1 12 Tf 14 TL 72 760 Td ' + ' '.join(f'({l}) Tj T*' for l in lines) + ' ET'
        objects.append(f'<</Length {len(stream)}>>stream\n{stream}\nendstream'); objects.append(f'<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents {len(objects)} 0 R>>'); kids.append(f'{len(objects)} 0 R')
    objects[1] = f'<</Type/Pages/Count {len(kids)}/Kids[{" ".join(kids)}]>>'
    out = '%PDF-1.4\n'; offsets = []
    for i, o in enumerate(objects, 1): offsets.append(len(out)); out += f'{i} 0 obj{o}endobj\n'
    start = len(out); out += f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n' + ''.join(f'{o:010} 00000 n \n' for o in offsets) + f'trailer<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{start}\n%%EOF'
    path.write_bytes(out.encode('latin-1')); return path


class BookImport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.d = Path(self.tmp.name)

    def tearDown(self): self.tmp.cleanup()

    def test_epub_keeps_reading_order_and_text_without_markup(self):
        text = read_book(epub(self.d / 'a.epub', ['<h1>Chapter 1</h1><p>“Run!” Mira <i>shouted</i>.</p><p>Rain &amp; mist.</p>', '<h1>Chapter 2</h1><p>Dawn.<br/>Quiet.</p>']))
        self.assertEqual(split_story(text), [('Chapter 1', '“Run!” Mira shouted.\n\nRain & mist.'), ('Chapter 2', 'Dawn.\nQuiet.')])

    def test_epub_chapters_named_only_by_title_are_numbered(self):
        text = read_book(epub(self.d / 'a.epub', ['<h2>The Gate</h2><p>One.</p>', '<h2>The Mist</h2><p>Two.</p>']))
        self.assertEqual(split_story(text), [('Chapter 1: The Gate', 'One.'), ('Chapter 2: The Mist', 'Two.')])

    def test_epub_titles_come_from_its_table_of_contents(self):
        # Real case: 592 chapter files with no headings, titles only in toc.ncx, a few titles repeated in the body.
        toc = '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>' + ''.join(
            f'<navPoint><navLabel><text>{t}</text></navLabel><content src="t%20{i}.xhtml#top"/></navPoint>' for i, t in ((0, 'Chapter 1 The Gate'), (1, 'Chapter 2 Mira’s Dream'), (3, 'Chatper 3 Black Door'))) + '</navMap></ncx>'
        book = epub(self.d / 'a.epub', ['<p>One.</p>', "<p>Chapter 2 Mira's Dream</p><p>Two.</p>", '<p>Still two.</p>', '<p>Three.</p>'], [('OPS/toc.ncx', toc)])
        self.assertEqual(split_story(read_book(book)), [('Chapter 1 The Gate', 'One.'), ('Chapter 2 Mira’s Dream', 'Two.\n\nStill two.'), ('Chapter 3: Chatper 3 Black Door', 'Three.')])

    def test_protected_epub_is_refused(self):
        lock = ('META-INF/encryption.xml', '<encryption><CipherReference URI="OPS/t%200.xhtml"/></encryption>')
        with self.assertRaisesRegex(ValueError, 'protected'): read_book(epub(self.d / 'a.epub', ['<p>x</p>'], [lock]))

    def test_pdf_drops_page_furniture_and_rejoins_sentences_across_pages(self):
        pages = [['MY NOVEL', 'Chapter 1', 'Mira walked slowly to the', '1'], ['MY NOVEL', 'old gate and stop-', 'ped there.', '2'], ['MY NOVEL', 'Chapter 2', 'She counted 42 lamps.', '3']]
        text = read_book(pdf(self.d / 'a.pdf', pages)); from local_engine import source_beats
        chapters = split_story(text); self.assertEqual([t for t, _ in chapters], ['Chapter 1', 'Chapter 2'])
        self.assertEqual([b['text'] for b in source_beats(chapters[0][1], {})], ['Mira walked slowly to the old gate and stopped there.'])
        self.assertEqual(chapters[1][1], 'She counted 42 lamps.')

    def test_scanned_pdf_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'scan'): read_book(pdf(self.d / 'a.pdf', [[], [], []]))

    def test_text_encodings(self):
        p = self.d / 'a.txt'
        for enc in ('utf-8', 'utf-8-sig', 'utf-16'): p.write_text('Chapter 1\nदीप', encoding=enc); self.assertEqual(split_story(read_book(p)), [('Chapter 1', 'दीप')])
        p.write_bytes(b'caf\xe9')
        with self.assertRaisesRegex(ValueError, 'UTF-8'): read_book(p)

    def test_cdr_and_damaged_files_explain_what_to_do(self):
        for name, words in (('a.cdr', 'PDF'), ('a.epub', 'damaged'), ('a.pdf', 'damaged'), ('a.docx', 'EPUB')):
            (self.d / name).write_bytes(b'nonsense')
            with self.assertRaisesRegex(ValueError, words): read_book(self.d / name)


if __name__ == '__main__':
    unittest.main()
