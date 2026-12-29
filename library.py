"""Light novel in, vertical-scroll GIF webtoon out. One folder per novel, 10-20 chapters per part.

Library/<Novel>/Webtoon/Part 01 (Chapters 1-10)/Chapter 0001/page-001.gif + index.html
Everything stays on this computer. Finished chapters are verified and never redrawn.
"""
from __future__ import annotations
import argparse, html, io, json, math, re, sqlite3, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features
import bubbles
from book_import import read_book
from studio import Studio, atomic, canonical, sha, sha_file, split_story, utf8_console
from local_engine import W, H, auto_run, create_identity, lock_identity

RENDERER = 'gif-v4'
FRAMES, FRAME_MS = 20, 120
PAPER, INK, NIGHT = '#ffffff', '#141821', '#10141d'
RESERVED = {'con', 'prn', 'aux', 'nul', *(f'{d}{i}' for d in ('com', 'lpt') for i in range(1, 10))}


def part_ranges(total, size):
    if type(size) is not int or not 10 <= size <= 20: raise ValueError('A part holds 10 to 20 chapters')
    return [(first, min(first + size - 1, total)) for first in range(1, total + 1, size)]


def folder_name(title):
    name = re.sub(r'\s+', ' ', re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', title)).strip(' .')[:80].strip(' .')
    if not name: raise ValueError('The novel needs a title')
    return '_' + name if name.split('.')[0].casefold() in RESERVED else name


def add_novel(library, story, title=None, part_size=10, scenes=14):
    if type(scenes) is not int or not 4 <= scenes <= 60: raise ValueError('Choose 4 to 60 scenes per chapter')
    story = Path(story)
    text = read_book(story); part_ranges(len(split_story(text)), part_size)
    root = Path(library).resolve() / folder_name(title or story.stem)
    if root.exists(): raise ValueError(f'{root.name} is already in the library')
    s = Studio(root)
    try: s.import_story(text); s.setmeta('part_size', part_size); s.setmeta('scenes_per_chapter', scenes); s.setmeta('novel_title', title or story.stem)
    finally: s.close()
    return root


def open_novel(root):
    if not (Path(root) / 'checkpoint.sqlite3').is_file(): raise ValueError('No novel in that folder; add it first')
    return Studio(root)


# ---- dialogue -------------------------------------------------------------------------------

def can_shape(): return features.check('raqm')


def font(size, bold=False):
    names = ('segoeuib.ttf', 'arialbd.ttf', 'DejaVuSans-Bold.ttf') if bold else ('segoeui.ttf', 'arial.ttf', 'DejaVuSans.ttf')
    for name in names:
        try: return ImageFont.truetype(name, size)
        except OSError: pass
    raise ValueError('No readable text font found')


def wrap(text, face, width):
    lines = []
    for paragraph in text.splitlines() or ['']:
        line = ''
        for word in paragraph.split():
            while face.getlength(word) > width: # an unbroken run longer than the bubble
                room = width - face.getlength(line + ' ') if line else width
                cut = next((i for i in range(len(word), 0, -1) if face.getlength(word[:i]) <= room), 0)
                if cut: line = (line + ' ' + word[:cut]).strip(); word = word[cut:]
                lines.append(line); line = ''
            trial = (line + ' ' + word).strip()
            if face.getlength(trial) <= width: line = trial
            else: lines.append(line); line = word
        lines.append(line)
    return lines


def checked_script(dialogue):
    if any('\u0590' <= c <= '\u0fff' for b in dialogue for c in b['speaker'] + b['text']) and not can_shape():
        raise ValueError('Hindi and other joined scripts cannot be drawn correctly in GIFs by this Pillow build; chapter held')


def shapes(text, face, label=None):
    """A few ways to break the text, so a bubble can be wide or tall to suit its picture."""
    out = {}
    for width in (170, 230, 290, 350, 420):
        lines = wrap(text, face, width); w = round(max(face.getlength(x) for x in lines)) + 2 * bubbles.PAD; h = bubbles.LINE * len(lines) + 2 * bubbles.PAD - 6
        if label: w = max(w, round(face.getlength(label) * .75) + 2 * bubbles.PAD); h += 22
        if h < 1.25 * w: out[len(lines)] = (max(w, 84), h, lines)
    return list(out.values()) or [(w, h, lines)]


def bubble_strip(dialogue):
    """Narration sits under its scene and never moves."""
    checked_script(dialogue)
    speech, name, pad, y, boxes = font(30), font(22, True), 24, 22, []
    for i, b in enumerate(dialogue):
        narrator = b['speaker'] == 'Narrator'; named = not narrator and bool(b['speaker']); lines = wrap(b['text'], speech, W - 80 - 2 * pad)
        width = round(max([speech.getlength(x) for x in lines] + [name.getlength(b['speaker']) if named else 0])) + 2 * pad
        height = 2 * pad + 40 * len(lines) + (30 if named else 0)
        x = (W - width) // 2 if narrator else 40 if i % 2 == 0 else W - 40 - width
        boxes.append((x, y, width, height, narrator, b['speaker'], lines)); y += height + 20
    strip = Image.new('RGB', (W, y + 12), NIGHT); d = ImageDraw.Draw(strip)
    for x, y, width, height, narrator, speaker, lines in boxes:
        if narrator and not any(c.isalnum() for c in ''.join(lines)): d.text((x + pad, y + pad - 4), '   '.join(lines), font=speech, fill='#b8925a'); continue # a scene break
        if narrator: d.rectangle((x, y, x + width, y + height), fill='#f5ecd9', outline='#b8925a', width=3)
        else: d.rounded_rectangle((x, y, x + width, y + height), 30, fill=PAPER, outline=INK, width=3)
        ty = y + pad - 4
        if not narrator and speaker: d.text((x + pad, ty), speaker, font=name, fill='#8a3b12'); ty += 30
        for line in lines: d.text((x + pad, ty), line, font=speech, fill=INK); ty += 40
    return strip


# ---- motion ---------------------------------------------------------------------------------

def moved(layer, motion, phase):
    """Same loops as the HTML reader, sampled so the last frame flows back into the first."""
    wave = math.sin(2 * math.pi * phase); swell = (1 - math.cos(2 * math.pi * phase)) / 2
    if motion == 'glow':
        out = layer.copy(); out.putalpha(layer.getchannel('A').point(lambda a: round(a * (1 - .22 * swell)))); return out
    if motion == 'drift': k, dx, oy = 1.03, W * .008 * wave, H / 2
    elif motion == 'push': k, dx, oy = 1 + .035 * swell, 0, H * .4 # slow camera move on a painted panel
    elif motion == 'breathe': k, dx, oy = 1 + .012 * swell, 0, H
    else: return layer
    return layer.transform((W, H), Image.Transform.AFFINE, (1 / k, 0, W / 2 - (W / 2 + dx) / k, 0, 1 / k, oy - oy / k), Image.Resampling.BICUBIC)


def closer(art, crop):
    """Part of the painting, enlarged; any extra room above continues it with a soft mirror image."""
    left, top, w, h, tall, room = crop; view = art.resize((W, tall), Image.Resampling.BICUBIC, (left, top, left + w, top + h))
    if not room: return view
    out = Image.new('RGBA', (W, tall + room)); above = view.crop((0, 0, W, room // 4)).resize((W, room)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).filter(ImageFilter.GaussianBlur(14))
    out.paste(above, (0, 0)); out.paste(view, (0, room)); return out


def page_gif(page, files):
    layers = []
    for l in page['layers']:
        with Image.open(io.BytesIO(files[l['src'].removeprefix('media/')])) as im: im = im.convert('RGBA')
        k = min(W / im.width, H / im.height); im = im.resize((round(im.width * k), round(im.height * k)), Image.Resampling.LANCZOS)
        canvas = Image.new('RGBA', (W, H)); canvas.paste(im, ((W - im.width) // 2, (H - im.height) // 2)); layers.append((canvas, 'push' if l['motion'] == 'none' and canvas.getchannel('A').getextrema()[0] == 255 else l['motion']))
    still = Image.new('RGBA', (W, H), NIGHT)
    for layer, _ in layers: still.alpha_composite(layer)
    cast = {c: v for c, v in page.get('cast', {}).items() if 'hair' in v}; checked_script(page['dialogue']); speech = font(bubbles.FACE)
    parts = bubbles.panels(page['dialogue'], bubbles.find_faces(still, cast), W, H, lambda item: shapes(item['text'], speech, item.get('label')), next(iter(cast), None)); tall = 0
    for p in parts:
        p['top'] = tall; p['over'] = bubbles.draw_bubbles(p['items'], p['boxes'], p['faces'], W, p['height'], speech); p['strip'] = bubble_strip(p['captions']) if p['captions'] else Image.new('RGB', (W, 24), NIGHT); tall += p['height'] + p['strip'].height
    frames = []
    for i in range(FRAMES):
        art = Image.new('RGBA', (W, H), NIGHT)
        for layer, motion in layers: art.alpha_composite(moved(layer, motion, i / FRAMES))
        frame = Image.new('RGB', (W, tall), NIGHT)
        for p in parts:
            view = art.copy() if p['crop'] is None else closer(art, p['crop']); view.alpha_composite(p['over'])
            frame.paste(view.convert('RGB'), (0, p['top'])); frame.paste(p['strip'], (0, p['top'] + p['height']))
        frames.append(frame)
    # One shared palette and no dithering: still pixels stay identical, so nothing flickers.
    palette = frames[0].quantize(256, Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    frames = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    out = io.BytesIO(); frames[0].save(out, 'GIF', save_all=True, append_images=frames[1:], duration=FRAME_MS, loop=0, disposal=1)
    return out.getvalue(), tall


# ---- publishing -----------------------------------------------------------------------------

def chapter_folder(s, chapter):
    total = s.db.execute('SELECT count(*) FROM chapters').fetchone()[0]
    for number, (first, last) in enumerate(part_ranges(total, int(s.meta('part_size', '10'))), 1):
        if first <= chapter <= last: return s.root / 'Webtoon' / f'Part {number:02} (Chapters {first}-{last})' / f'Chapter {chapter:04}'
    raise ValueError('Unknown chapter')


def is_published(folder, receipt):
    try:
        m = json.loads((folder / 'chapter.json').read_text(encoding='utf-8'))
        return m['receipt'] == receipt and m['renderer'] == RENDERER and all(sha_file(folder / n) == d for n, d in m['files'].items())
    except (OSError, ValueError, KeyError, TypeError, AttributeError): return False


def write_pages(folder, title, pages, files):
    """One GIF per scene plus a page to scroll them; returns each file's digest."""
    digests = {}; body = []
    for i, page in enumerate(pages, 1):
        data, height = page_gif(page, files); name = f'page-{i:03}.gif'; atomic(folder / name, data); digests[name] = sha(data)
        alt = html.escape(' '.join(f"{b['speaker']}: {b['text']}" if b['speaker'] else b['text'] for b in page['dialogue']), quote=True)
        body.append(f'<img src="{name}" width="{W}" height="{height}" loading="lazy" alt="{alt}">')
    t = html.escape(title); reader = f'<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{t}</title><style>body{{margin:0;background:{NIGHT};color:#eee;font:18px system-ui}}main{{max-width:{W}px;margin:auto}}h1{{padding:1rem}}img{{display:block;width:100%;height:auto}}</style><main><h1>{t}</h1>{"".join(body)}</main></html>'.encode()
    atomic(folder / 'index.html', reader); digests['index.html'] = sha(reader); return digests


def publish(s):
    """Write every finished chapter that is missing or damaged. chapter.json goes last and marks it complete."""
    written = []
    for row in s.db.execute("SELECT id,receipt FROM chapters WHERE state='done' ORDER BY id").fetchall():
        folder = chapter_folder(s, row['id'])
        if is_published(folder, row['receipt']): continue
        title, pages, files, _ = s._prepare(row['id']); digests = write_pages(folder, title, pages, files)
        atomic(folder / 'chapter.json', canonical({'chapter': row['id'], 'receipt': row['receipt'], 'renderer': RENDERER, 'review': s.meta(f"review-{row['id']:04}"), 'files': digests}))
        written.append(row['id'])
    return written


def preview_folder(s, chapter): return s.root / 'Review' / f'Chapter {chapter:04}'


def preview(s, chapter):
    """Finished-looking pages for a drawn chapter that nobody has approved yet."""
    row = s.db.execute('SELECT candidate_digest FROM chapters WHERE id=?', (chapter,)).fetchone()
    if not row or not row['candidate_digest']: raise ValueError(f'Chapter {chapter} has no drawn panels to preview')
    plan = json.loads((s.root / 'candidates' / f"{chapter:04}-{row['candidate_digest']}.json").read_text(encoding='utf-8'))
    title, pages, files, _ = s._prepare(chapter, {**plan, 'approved': True}); folder = preview_folder(s, chapter); write_pages(folder, title, pages, files); return folder


def drop_preview(s, chapter):
    folder = preview_folder(s, chapter)
    for f in [*folder.glob('page-*.gif'), folder / 'index.html']: f.unlink(missing_ok=True)
    if folder.exists() and not any(folder.iterdir()): folder.rmdir()


def approve_chapter(s, chapter, review='reviewed by a person'):
    """Accept the drawn panels. The label is written into the finished chapter, so unattended ones stay recognisable."""
    row = s.db.execute('SELECT state,candidate_digest FROM chapters WHERE id=?', (chapter,)).fetchone()
    if not row or row['state'] != 'blocked' or not row['candidate_digest']: raise ValueError(f'Chapter {chapter} has no drawn panels waiting for review')
    s.setmeta(f'review-{chapter:04}', review); s.approve_plan(chapter)
    for f in (s.root / 'cache' / f'{chapter:04}').glob('*.json'): f.unlink() # the approved chapter holds these pictures
    drop_preview(s, chapter)


def redraw(s, chapter, pages):
    """pages: {page number: new description, or None to try the same one again}. Other pages are reused."""
    row = s.db.execute('SELECT state,candidate_digest,approved_digest FROM chapters WHERE id=?', (chapter,)).fetchone()
    if not row or row['state'] != 'blocked' or not row['candidate_digest'] or row['approved_digest']: raise ValueError(f'Chapter {chapter} has no drawn panels waiting for review')
    path = s.root / 'storyboards' / f'{chapter:04}.json'
    if not path.exists(): raise ValueError(f'Chapter {chapter} has no storyboard to redraw from')
    board = json.loads(path.read_text(encoding='utf-8'))
    if not pages or any(not 1 <= p <= len(board['scenes']) for p in pages): raise ValueError(f"Choose a page from 1 to {len(board['scenes'])}")
    for page, words in pages.items():
        scene = board['scenes'][page - 1]; scene['take'] = scene.get('take', 0) + 1
        if words: scene['direction'] = words
    # Release the old drawing first: a stop here only means the same pages are assembled again.
    s.db.execute("UPDATE chapters SET state='queued',reason=NULL,candidate_digest=NULL,qa_digest=NULL WHERE id=? AND state='blocked' AND approved_digest IS NULL", (chapter,))
    atomic(path, canonical(board)); drop_preview(s, chapter)


def run(s, allow_battery=False):
    with s.exclusive_worker():
        while True:
            for chapter in publish(s): print('published chapter', chapter, flush=True)
            state = auto_run(s, once=True, allow_battery=allow_battery)
            if state != 'done': return state


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--library', default='Library'); sub = p.add_subparsers(dest='cmd', required=True)
    q = sub.add_parser('add'); q.add_argument('story'); q.add_argument('--title'); q.add_argument('--part-size', type=int, default=10); q.add_argument('--scenes', type=int, default=14)
    q = sub.add_parser('characters'); q.add_argument('novel'); q.add_argument('spec'); q.add_argument('--art', help='folder with <id>-front.png, <id>-side.png and <id>-back.png')
    q = sub.add_parser('approve-chapter'); q.add_argument('novel'); q.add_argument('chapter', type=int); q.add_argument('--reviewed', action='store_true')
    q = sub.add_parser('redraw'); q.add_argument('novel'); q.add_argument('chapter', type=int); q.add_argument('page', type=int); q.add_argument('--description')
    q = sub.add_parser('preview'); q.add_argument('novel'); q.add_argument('chapter', type=int)
    q = sub.add_parser('approve-characters'); q.add_argument('novel'); q.add_argument('--reviewed', action='store_true')
    q = sub.add_parser('run'); q.add_argument('novel'); q.add_argument('--allow-battery', action='store_true')
    q = sub.add_parser('status'); q.add_argument('novel'); a = p.parse_args(argv); s = None
    try:
        if a.cmd == 'add': print('Added:', add_novel(a.library, a.story, a.title, a.part_size, a.scenes)); return 0
        s = open_novel(Path(a.library) / folder_name(a.novel))
        if a.cmd == 'redraw': redraw(s, a.chapter, {a.page: a.description}); print('Page', a.page, 'will be redrawn on the next run')
        elif a.cmd == 'preview': print('Open', preview(s, a.chapter) / 'index.html')
        elif a.cmd == 'characters': create_identity(s, json.loads(Path(a.spec).read_text(encoding='utf-8')), a.art); print('Review the sheets in', s.root / 'assets' / 'identity')
        elif a.cmd == 'approve-characters':
            if not a.reviewed: raise ValueError('Look at the character sheets first, then add --reviewed')
            lock_identity(s); print('Characters approved')
        elif a.cmd == 'approve-chapter':
            if not a.reviewed: raise ValueError('Look at the drawn panels first, then add --reviewed')
            approve_chapter(s, a.chapter); print('Approved chapter', a.chapter)
        elif a.cmd == 'run':
            state = run(s, a.allow_battery); print(state)
            for b in s.status()['blocked']: print(f"Chapter {b['id']} is held: {b['reason']}")
            return 0 if state == 'idle' else 1
        else: print(json.dumps(s.status(), indent=2, ensure_ascii=False))
    except (OSError, ValueError, KeyError, sqlite3.Error) as e: print('Error:', e, file=sys.stderr); return 2
    finally:
        if s: s.close()
    return 0


if __name__ == '__main__': utf8_console(); raise SystemExit(main())
