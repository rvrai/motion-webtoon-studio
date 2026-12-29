"""Put speech inside the picture like a printed webtoon: find who is where, then place bubbles that point at the
speaker without covering a face. Uses only colours the character sheets already define; no extra model."""
from __future__ import annotations
import itertools
import numpy as np
from PIL import Image

SMALL = (144, 180) # faces are searched on a small copy; one unit is five page pixels
SCALES = (8, 11, 15, 20, 27, 36, 48)


def rgb(h): return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], float)


def window(mask, k):
    """Mean of mask over a k x k window centred on each pixel (zero outside the picture)."""
    p = np.pad(mask, ((k // 2 + 1, k - k // 2), (k // 2 + 1, k - k // 2))).cumsum(0).cumsum(1); h, w = mask.shape
    return (p[k:k + h, k:k + w] - p[:h, k:k + w] - p[k:k + h, :w] + p[:h, :w]) / k / k


def shift(m, dy, dx):
    out = np.zeros_like(m); h, w = m.shape
    out[max(0, -dy):min(h, h - dy), max(0, -dx):min(w, w - dx)] = m[max(0, dy):min(h, h + dy), max(0, dx):min(w, w + dx)]; return out


def skin_mask(image):
    a = np.asarray(image.convert('RGB').resize(SMALL, Image.Resampling.BOX)).astype(float); r, g, b = a[..., 0], a[..., 1], a[..., 2]; warm = (r - b) - np.median(r - b)
    return ((warm > 18) & (r > 85) & (r >= g - 4) & (a.mean(-1) > 60)).astype(float)


def face_scores(image, person):
    a = np.asarray(image.convert('RGB').resize(SMALL, Image.Resampling.BOX)).astype(float); r, g, b = a[..., 0], a[..., 1], a[..., 2]; light = a.mean(-1)
    warm = (r - b) - np.median(r - b); skin = skin_mask(image)
    hair = rgb(person['hair']); level = hair.mean(); vivid = hair.max() - hair.min(); spread = a.max(-1) - a.min(-1)
    if level < 60: top = (light < 62)
    elif vivid < 30: top = (light > max(95, np.median(light) + 15)) & (spread < 66) & (r - b < 30) & (spread < np.median(spread) + 12) # lighter than the scene, not more tinted
    else: top = (light > 25) & (light < level + 45) & (((a - light[..., None]) @ (hair - level)) / (np.linalg.norm(hair - level) + 1) > 6)
    top = top.astype(float); best = None; dark = (light < 62).astype(float) if level >= 60 and vivid < 30 else None
    for k in SCALES:
        face = window(skin, k); above = window(top, k); j = max(2, round(k * .75))
        crown = np.maximum.reduce([shift(above, -j, 0), shift(above, -j, -j // 2) * .95, shift(above, -j, j // 2) * .95, shift(above, 0, -j) * .8, shift(above, 0, j) * .8])
        if dark is not None: crown = crown * np.clip(1.2 - 1.6 * np.maximum(shift(window(dark, k), -j, 0), shift(window(dark, k), -k, 0)), 0, 1) # dark hair above: a pale face, not grey hair
        rim = window(skin, k * 2) # a face is an island: skin colour must not continue all around it
        score = np.minimum(face, .75) * np.minimum(crown, .7) * np.clip(1.25 - rim, .3, 1) * k ** .25 * (1 - .35 * np.linspace(0, 1, SMALL[1])[:, None])
        y, x = np.unravel_index(score.argmax(), score.shape); layer = (score, k)
        best = [layer] if best is None else best + [layer]
    return best


def find_faces(image, people):
    """{id: (centre x, centre y, size)} as fractions of the picture; people nobody can be sure about are left out."""
    options = {}; skin = skin_mask(image); near = {}

    def whole(x, y, k):
        """A big close-up is found by its brow first; grow over the rest of the face."""
        while k < 70:
            wide = round(k * 1.3); a, b = max(0, y - k // 2), max(0, x - k // 2)
            if wide not in near: near[wide] = window(skin, wide)
            part = near[wide][a:y + k // 2 + 1, b:x + k // 2 + 1]
            if part.max() < .5: break
            dy, dx = np.unravel_index(part.argmax(), part.shape); y, x, k = a + dy, b + dx, wide
        return int(x), int(y), k

    def same(p, q): return abs(p[1] - q[1]) < .8 * max(p[3], q[3]) and abs(p[2] - q[2]) < 1.2 * max(p[3], q[3])

    for cid, person in people.items():
        found = []; kept = []
        for score, k in face_scores(image, person):
            score = score.copy()
            for _ in range(3):
                y, x = np.unravel_index(score.argmax(), score.shape)
                if score[y, x] < .16: break
                found.append((float(score[y, x]), *whole(x, y, k))); score[max(0, y - k):y + k, max(0, x - k):x + k] = 0
        for p in sorted(found, reverse=True): # one entry per place, so a second face is not crowded out
            if not any(same(p, q) for q in kept): kept.append(p)
        options[cid] = kept[:6] + [None]

    def value(pick):
        real = [p for p in pick if p]
        return -1 if any(same(p, q) for p, q in itertools.combinations(real, 2)) else sum(p[0] for p in real)
    pick = max(itertools.product(*options.values()), key=value) if options else ()
    return {cid: (p[1] / SMALL[0], p[2] / SMALL[1], p[3] / SMALL[0]) for cid, p in zip(options, pick) if p}


# ---- what kind of text -----------------------------------------------------------------------------------
QUOTES = {"'": "'", '‘': '’'}
FACE, LINE, PAD, GAP = 27, 35, 24, 12


def kind(beat):
    """speech, thought ('What?'), system ([Welcome...]) or caption (narration, which stays under the picture)."""
    text = beat['text'].strip()
    if beat['speaker'] != 'Narrator': return 'speech'
    if len(text) > 2 and text[0] == '[' and text[-1] == ']': return 'system'
    if len(text) > 2 and QUOTES.get(text[0]) == text[-1]: return 'thought'
    return 'caption'


def split_text(text, limit=130):
    """Long speeches become linked bubbles, cut after sentences where possible; no word is lost."""
    import re
    out = ['']
    for part in re.findall(r'\S.*?(?:[.!?…]+["”’\']*(?=\s|$)|$)', ' '.join(text.split())):
        pieces = [part]
        while len(pieces[-1]) > limit * 1.4: # one huge sentence: cut at a space, or inside an endless word
            last = pieces.pop(); cut = last.rfind(' ', 1, limit) if ' ' in last[1:limit] else limit; pieces += [last[:cut].strip(), last[cut:].strip()]
        for piece in pieces:
            if out[-1] and len(out[-1]) + len(piece) >= limit: out.append(piece)
            else: out[-1] = (out[-1] + ' ' + piece).strip()
    return out


# ---- where it goes ---------------------------------------------------------------------------------------
def heads(faces, width, height):
    """Areas a bubble may never touch: the face with its hair and chin, in page pixels."""
    out = {}
    for cid, (x, y, size) in faces.items(): s = size * width; out[cid] = (x * width - s * .85, y * height - s * 1.1, x * width + s * .85, y * height + s * .95)
    return out


def touching(a, b, gap=0): return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


def crosses(p, q, box):
    return any(box[0] < p[0] + (q[0] - p[0]) * t / 12 < box[2] and box[1] < p[1] + (q[1] - p[1]) * t / 12 < box[3] for t in range(1, 12))


def place(items, faces, width, height, measure):
    """Boxes for every item in reading order, or None when they do not all fit. measure(item) lists (w, h, lines)."""
    avoid = heads(faces, width, height); beam = [(0.0, [])]
    for number, item in enumerate(items):
        target = avoid.get(item.get('by')); others = [b for c, b in avoid.items() if c != item.get('by')]; following = []
        mouth = ((target[0] + target[2]) / 2, (target[1] + target[3]) / 2) if target else None
        for cost, boxes in beam:
            last = boxes[-1] if boxes else None
            for w, h, lines in measure(item):
                for x in range(14, width - w - 13, 34):
                    for y in range(14, height - h - 13, 26):
                        box = (x, y, x + w, y + h, lines)
                        if last and (y < last[1] + 20 or (y < last[3] and x < last[0])): continue # read down, then right
                        if any(touching(box, a) for a in avoid.values()) or any(touching(box, b, GAP) for b in boxes): continue
                        middle = (x + w / 2, y + h / 2); price = .55 * y / height + .5 * max(0, h / w - .6)
                        for f in avoid.values(): # bodies hang below heads; covering them is allowed but not liked
                            s = f[2] - f[0]; body = (f[0] - s * .4, f[3], f[2] + s * .4, f[3] + s * 3.2)
                            if touching(box, body): price += .5
                        if mouth:
                            price += .9 * (abs(middle[0] - mouth[0]) + abs(middle[1] - mouth[1])) / (width + height) * 2 + .3 * (y > target[3])
                            if any(crosses(middle, mouth, o) for o in others) or any(crosses(middle, mouth, b) for b in boxes): price += 1.2
                        else: price += .2 * abs(middle[0] - width / 2) / width
                        following.append((cost + price, boxes + [box]))
        if not following: return None
        following.sort(key=lambda c: c[0]); beam = []; near = set()
        for c in following: # keep different arrangements, not forty copies of one
            key = (c[1][-1][0] // 100, c[1][-1][1] // 80, c[1][-1][2] // 60)
            if key not in near: near.add(key); beam.append(c)
            if len(beam) == 14: break
    return beam[0][1]


# ---- drawing ---------------------------------------------------------------------------------------------
def draw_bubbles(items, boxes, faces, width, height, face, ink='#15151c', paper='#ffffff'):
    """A transparent layer with every bubble. Shapes are drawn at three times the size for smooth edges."""
    from PIL import ImageDraw
    import math
    k = 3; layer = Image.new('RGBA', (width * k, height * k)); d = ImageDraw.Draw(layer); avoid = heads(faces, width, height)
    def outline(box, power, grow=0):
        cx, cy, a, b = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, (box[2] - box[0]) / 2 + grow, (box[3] - box[1]) / 2 + grow
        for i in range(180):
            t = 2 * math.pi * i / 180; c, s = math.cos(t), math.sin(t)
            yield (cx + a * math.copysign(abs(c) ** (2 / power), c)) * k, (cy + b * math.copysign(abs(s) ** (2 / power), s)) * k
    for item, box in zip(items, boxes):
        target = avoid.get(item.get('by')); style = item['kind']; cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2; tip = None
        if target and not item.get('linked'):
            mx, my = (target[0] + target[2]) / 2, (target[1] + target[3]) / 2; reach = math.hypot(cx - mx, cy - my) or 1; stop = min(1, (max(target[2] - target[0], target[3] - target[1]) * .5 + 6) / reach)
            tip = (mx + (cx - mx) * stop, my + (cy - my) * stop)
        for grow, colour in ((3, ink), (0, paper)):
            if style == 'system':
                d.rounded_rectangle([v * k for v in (box[0] - grow, box[1] - grow, box[2] + grow, box[3] + grow)], 10 * k, fill='#7fe3ff' if grow else (10, 26, 52, 235)); continue
            if style == 'thought':
                points = list(outline(box, 3.4)); step = 9; r = 19 + grow
                for x, y in points[::step]: d.ellipse((x - r * k, y - r * k, x + r * k, y + r * k), fill=colour)
                if tip:
                    for t, size in ((.62, 11), (.8, 7), (.95, 4)):
                        # start the trail at the cloud's edge, not its centre
                        x, y = edge(box, tip); x, y = x + (tip[0] - x) * t, y + (tip[1] - y) * t; size += grow; d.ellipse(((x - size) * k, (y - size) * k, (x + size) * k, (y + size) * k), fill=colour)
            elif tip:
                angle = math.atan2(tip[1] - cy, tip[0] - cx); half = min(17, (box[3] - box[1]) / 4) + grow; nx, ny = -math.sin(angle) * half, math.cos(angle) * half; ex, ey = edge(box, tip); ex, ey = ex - math.cos(angle) * 16, ey - math.sin(angle) * 16
                far = min(1, 120 / (math.hypot(tip[0] - ex, tip[1] - ey) or 1)); others = [b for b in boxes if b is not box]
                while far > 0 and any(tail_hits((ex, ey), tip, t * far / 20, half * (1 - t / 20) + 6, b) for b in others for t in range(21)): far -= .02 # stop short of anybody else's words
                far = max(0, far); px, py = ex + (tip[0] - ex) * far + math.cos(angle) * grow * 2, ey + (tip[1] - ey) * far + math.sin(angle) * grow * 2
                d.polygon([(v * k) for p in ((ex + nx, ey + ny), (px, py), (ex - nx, ey - ny)) for v in p], fill=colour)
            d.polygon(list(outline(box, 3.4, grow)), fill=colour)
    layer = layer.resize((width, height), Image.Resampling.LANCZOS); d = ImageDraw.Draw(layer)
    for item, box in zip(items, boxes):
        y = (box[1] + box[3]) / 2 - LINE * len(box[4]) / 2
        if item.get('label'): small = face.font_variant(size=19); y += 11; d.text(((box[0] + box[2]) / 2 - small.getlength(item['label']) / 2, y - 24), item['label'], font=small, fill='#9a3d12')
        for line in box[4]: d.text(((box[0] + box[2]) / 2 - face.getlength(line) / 2, y - 2), line, font=face, fill='#d9f6ff' if item['kind'] == 'system' else ink); y += LINE
    return layer


def tail_hits(start, tip, t, wide, box):
    x, y = start[0] + (tip[0] - start[0]) * t, start[1] + (tip[1] - start[1]) * t
    return box[0] - wide < x < box[2] + wide and box[1] - wide < y < box[3] + wide


def edge(box, tip):
    """Where the line from the bubble's centre to the tip leaves its box."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2; dx, dy = tip[0] - cx, tip[1] - cy
    t = min((box[2] - box[0]) / 2 / (abs(dx) or 1e-6), (box[3] - box[1]) / 2 / (abs(dy) or 1e-6), 1); return cx + dx * t, cy + dy * t


# ---- a scene becomes panels ------------------------------------------------------------------------------
def crop_for(faces, by, turn, width, height):
    """A closer view of the same painting, with the next speaker's face low enough to leave room above it."""
    x, y, size = faces.get(by) or next(iter(faces.values()), (.5, .4, .1)); biggest = max([f[2] for f in faces.values()] or [size])
    zoom = max(1, min((1.3, 1.5)[turn % 2], .2 / biggest)); tall = 660 if biggest < .24 else 760; w, h = width / zoom, tall / zoom # never zoom until a face fills the panel
    left = min(max(0, x * width - w / 2), width - w); top = min(max(0, y * height - h * .62), height - h)
    return (left, top, w, h, tall, 0)


ROOM = 250 # extra ceiling or sky above a close face, so speech never has to cover it


def seen_in(faces, crop, width, height):
    left, top, w, h, tall, room = crop; out = {}
    for cid, (x, y, s) in faces.items():
        nx, ny = (x * width - left) / w, (y * height - top) / h
        if -.05 < nx < 1.05 and -.05 < ny < 1.05: out[cid] = (nx, (ny * tall + room) / (tall + room), s * width / w)
    return out


def panels(dialogue, faces, width, height, measure, lead=None):
    """[{crop or None, height, faces, items, boxes, captions}] keeping the chapter's order as far as possible."""
    out = [{'crop': None, 'height': height, 'faces': faces, 'items': [], 'boxes': [], 'captions': []}]
    for beat in dialogue:
        what = kind(beat)
        if what == 'caption': out[-1]['captions'].append(beat); continue
        by = beat.get('by') or (lead if what == 'thought' else None)
        for i, text in enumerate(split_text(beat['text'])):
            item = {'kind': what, 'text': text, 'by': by, 'linked': i > 0}; now = out[-1]; boxes = None
            if what == 'speech' and by not in now['faces'] and i == 0: item['label'] = beat['speaker']
            if len(now['items']) < 4 and not now.get('full') and not (len(now['captions']) > 2 and len(now['items']) > 1): boxes = place(now['items'] + [item], now['faces'], width, now['height'], measure)
            if boxes is None:
                crop = crop_for(faces, by, len(out), width, height); view = seen_in(faces, crop, width, height); item['linked'] = False; item.pop('label', None)
                if what == 'speech' and by not in view: item['label'] = beat['speaker']
                boxes = place([item], view, width, crop[4], measure); full = False
                if boxes is None: crop = (*crop[:5], ROOM); view = seen_in(faces, crop, width, height); boxes = place([item], view, width, crop[4] + ROOM, measure)
                if boxes is None: full = True; boxes = place([item], {}, width, crop[4] + ROOM, measure) # nothing else fits; keep this one alone
                if boxes is None: raise ValueError('A line of dialogue is too long to place in its picture')
                now = {'crop': crop, 'height': crop[4] + crop[5], 'faces': view, 'items': [], 'boxes': [], 'captions': [], 'full': full}; out.append(now)
            now['items'].append(item); now['boxes'] = boxes
    return out
