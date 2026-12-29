"""Read a novel from EPUB, PDF or text into plain chapter text. Local only; nothing is executed or fetched."""
from __future__ import annotations
import posixpath, re, zipfile
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree
from studio import MAX_STORY, _headings

MAX_FILE = 512 * 1024 * 1024
BLOCKS = {'p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'blockquote', 'section', 'article', 'tr', 'hr', 'pre', 'dd', 'dt', 'figure'}
SKIP = {'head', 'style', 'script', 'svg', 'rt', 'rp'}


class Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.blocks = [['', '']]; self.skip = 0; self.heading = ''

    def handle_starttag(self, tag, attrs):
        if tag in SKIP: self.skip += 1
        elif tag == 'br': self.blocks[-1][1] += '\n'
        elif tag in BLOCKS:
            self.heading = tag if tag in ('h1', 'h2', 'h3') else ''; self.blocks.append([self.heading, ''])

    def handle_startendtag(self, tag, attrs):
        if tag not in SKIP: self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in SKIP: self.skip = max(0, self.skip - 1)
        elif tag in BLOCKS: self.blocks.append(['', ''])

    def handle_data(self, data):
        if not self.skip: self.blocks[-1][1] += re.sub(r'\s+', ' ', data)

    def result(self):
        clean = [(h, '\n'.join(x.strip() for x in t.split('\n')).strip()) for h, t in self.blocks]
        return [(h, t) for h, t in clean if t]


def with_titles(docs, titles):
    """The table of contents names the chapters; files it does not list continue the one before."""
    plain = lambda s: re.sub(r'\W+', '', s).casefold(); out, number = [], 0
    for doc, title in zip(docs, titles):
        blocks = [t for _, t in doc]
        if title:
            number += 1; out.append(title if any(_headings(title)) else f'Chapter {number}: {title}')
            if len(blocks) > 1 and plain(blocks[0]) == plain(title): blocks = blocks[1:]
        out += blocks
    return '\n\n'.join(out)


def read_epub(path):
    try:
        with zipfile.ZipFile(path) as z:
            def load(name):
                if z.getinfo(name).file_size > MAX_STORY: raise ValueError('A page inside this EPUB is unreasonably large')
                return z.read(name)
            def xml(name):
                data = load(name)
                if b'<!ENTITY' in data: raise ValueError('This EPUB uses unsupported XML entities')
                return ElementTree.fromstring(data)
            opf = next(e.get('full-path') for e in xml('META-INF/container.xml').iter() if e.tag.endswith('rootfile'))
            book = xml(opf); base = posixpath.dirname(opf); items, order = {}, []
            for e in book.iter():
                tag = e.tag.rsplit('}', 1)[-1]
                if tag == 'item' and 'html' in e.get('media-type', '') and 'nav' not in e.get('properties', '').split():
                    items[e.get('id')] = posixpath.normpath(posixpath.join(base, unquote(e.get('href'))))
                elif tag == 'itemref' and e.get('linear') != 'no': order.append(e.get('idref'))
            pages = [items[i] for i in order if i in items]
            if 'META-INF/encryption.xml' in z.namelist():
                locked = {posixpath.normpath(unquote(e.get('URI', ''))) for e in xml('META-INF/encryption.xml').iter() if e.tag.endswith('CipherReference')}
                if locked & set(pages): raise ValueError('This EPUB is copy-protected and cannot be read; use an unprotected copy you have the rights to')
            titles = {}
            for name in (n for n in z.namelist() if n.lower().endswith('.ncx')):
                for point in (e for e in xml(name).iter() if e.tag.endswith('navPoint')):
                    label = next((e.text for e in point.iter() if e.tag.endswith('}text') or e.tag == 'text'), None); src = next((e.get('src') for e in point.iter() if e.tag.endswith('content')), None)
                    if label and src: titles.setdefault(posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(src.split('#')[0]))), ' '.join(label.split()))
            docs = []; listed = []; size = 0
            for name in pages:
                data = load(name); size += len(data)
                if size > 4 * MAX_STORY: raise ValueError('This EPUB holds too much text')
                parser = Text(); parser.feed(data.decode('utf-8-sig', errors='strict')); parser.close()
                if parser.result(): docs.append(parser.result()); listed.append(titles.get(name))
    except (zipfile.BadZipFile, KeyError, StopIteration, ElementTree.ParseError, UnicodeDecodeError, TypeError) as e:
        raise ValueError('This EPUB is damaged or not a real EPUB file') from e
    if sum(map(bool, listed)) >= 2: return with_titles(docs, listed)
    text = '\n\n'.join(t for doc in docs for _, t in doc)
    if any(_headings(text)): return text
    # Chapters titled only by name: number them so the importer can split the book.
    out, number = [], 0
    for doc in docs:
        head = next((t for h, t in doc if h), None)
        if head: number += 1; doc = [('', f'Chapter {number}: ' + ' '.join(head.split()))] + [b for b in doc if b != next(x for x in doc if x[0])]
        out += [t for _, t in doc]
    return '\n\n'.join(out)


def read_pdf(path):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    try:
        pdf = PdfReader(path)
        if pdf.is_encrypted: raise ValueError('This PDF is password-protected; use an unprotected copy you have the rights to')
        pages = [[l.strip() for l in (p.extract_text() or '').splitlines() if l.strip()] for p in pdf.pages]
    except (PyPdfError, OSError, KeyError, TypeError, IndexError, RecursionError) as e: raise ValueError('This PDF is damaged or not a real PDF file') from e
    if sum(len(l) for p in pages for l in p) < 20 * max(1, len(pages)) * .5: raise ValueError('This PDF looks like a scan: it holds pictures of pages, not text. Use a text PDF or EPUB')
    # Running titles repeat at page edges; bare numbers there are page numbers. A heading is never dropped.
    edges = Counter(l for p in pages for l in {*p[:1], *p[-1:]}); repeated = {l for l, n in edges.items() if n >= 3 and n > len(pages) * .4 and not any(_headings(l))}
    furniture = lambda l: l in repeated or re.fullmatch(r'[-–—\s]*(?:page\s+)?\d{1,5}[-–—\s]*', l, re.I)
    lines = []
    for p in pages:
        while p and furniture(p[0]): p = p[1:]
        while p and furniture(p[-1]): p = p[:-1]
        lines += p
    return re.sub(r'(?<=[a-z])-\n(?=[a-z])', '', '\n'.join(lines))


def read_text(path):
    data = path.read_bytes()
    try: return data.decode('utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig')
    except UnicodeDecodeError as e: raise ValueError('Save this text file as UTF-8 and try again') from e


def read_book(path):
    path = Path(path); kind = path.suffix.lower()
    if kind == '.cdr': raise ValueError('This app cannot read text out of CorelDRAW files. In CorelDRAW, use File > Publish to PDF, then import the PDF')
    reader = {'.epub': read_epub, '.pdf': read_pdf, '.txt': read_text, '.md': read_text}.get(kind)
    if not reader: raise ValueError('Use an EPUB, PDF, .txt or .md novel')
    if path.stat().st_size > (MAX_STORY if reader is read_text else MAX_FILE): raise ValueError('This file is too large')
    text = reader(path)
    if not text.strip(): raise ValueError('No story text was found in this file')
    return text
