"""Unattended production with local models only: plan, design, draw and publish a range of chapters.
Each stage is its own process, so the text and picture models are never in memory together. Every finished
picture, plan and chapter is saved, so stopping at any moment loses at most the picture being drawn."""
from __future__ import annotations
import argparse, gc, http.client, json, shutil, socket, subprocess, sys, time
from pathlib import Path
import library
from local_engine import SceneRefused, create_identity, distinct_names, extend_identity, lock_identity, png_bytes, prepare_auto_chapter
from produce import load_bible, plan_chapters
from studio import ac_connected, atomic, canonical, sha, utf8_console

HERE = Path(__file__).resolve().parent
ART_MODEL, TEXT_MODEL = HERE / 'models/FLUX.2-klein-4B-int4-ov', HERE / 'models/Qwen3-8B-int4-ov'
BATCH, TAKES, MIN_DISK_GB, PORT, PAUSE = 5, 3, 5, 8766, 10
SHEET = 'Full-body character design, one figure standing straight, facing the viewer, whole body from head to feet visible, plain light grey background, full-color painted cel shading, crisp inked outlines, modern Korean action drama illustration, no text, no logos. '
PLACE = 'Empty place, nobody present, highly detailed full-color painted background, cel shading, crisp inked outlines, cinematic light, strong perspective depth, no text, no signs. '
SAME = 'The exact same character as in the picture, same face, hair, clothes and shoes, '
OUTFIT = SAME.replace(', clothes and shoes', ' and body') + 'same standing pose facing the viewer, whole body visible, plain light grey background, one figure only, no text. Only the clothes change. New look: '
VIEWS = {'side': SAME + 'now standing in full side profile facing right, whole body visible, plain light grey background, one figure only, no text.',
         'back': SAME + 'now seen from directly behind, back of the head visible, face not visible, whole body visible, plain light grey background, one figure only, no text.'}


def say(event, **details): print(json.dumps({'event': event, **details}, ensure_ascii=False), flush=True)


def read(path, default): return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def cast_ids(s): return set(read(s.root / 'assets/identity.json', {'characters': {}})['characters']) if s.meta('identity_digest') else set()


def scene_manifest(s):
    manifest = read(s.root / 'scenes.json', {'scenes': {}}); return manifest, sha(canonical(manifest))


def todo(s, first, last): return [r['id'] for r in s.db.execute("SELECT id FROM chapters WHERE id BETWEEN ? AND ? AND state!='done' ORDER BY id", (first, last))]


# ---- design ----------------------------------------------------------------------------------------------
def undesigned(s):
    bible = load_bible(s); places = scene_manifest(s)[0]['scenes']; cast = cast_ids(s)
    people = sorted((k for k in bible['characters'] if k not in cast), key=lambda k: ('base' in bible['characters'][k], k)) # a person before their other outfits
    return people, [k for k in bible['locations'] if k not in places]


def approve_characters(s, ids):
    whole = load_bible(s); taken = [c['name'] for c in read(s.root / 'assets/identity.json', {'characters': {}})['characters'].values()] if s.meta('identity_digest') else []
    new = distinct_names({k: whole['characters'][k] for k in ids}, taken); changed = {k: v for k, v in new.items() if v != whole['characters'][k]}
    if changed:
        whole['characters'].update(changed); atomic(s.root / 'bible.json', canonical(whole))
        for v in changed.values(): say('note', text=f"Two characters had the same name; the newer one is now {v['name']}")
    bible = whole['characters']; spec = {'characters': {k: bible[k] for k in ids}}; art = s.root / 'designs/pending'
    if s.meta('identity_digest'): extend_identity(s, spec, art)
    else: create_identity(s, spec, art); lock_identity(s)


def redesign(s, cid):
    """Throw away a design nobody has approved yet; the next run paints it again differently."""
    if cid in cast_ids(s): raise ValueError('Already approved and cannot be redesigned')
    path = s.root / 'designs/takes.json'; takes = read(path, {}); takes[cid] = takes.get(cid, 0) + 1; atomic(path, canonical(takes))
    for view in ('front', 'side', 'back'): (s.root / 'designs/pending' / f'{cid}-{view}.png').unlink(missing_ok=True)


def design(s, paint, make_edit, auto):
    """paint(prompt, seed) makes pictures from words; make_edit() gives edit(prompt, image, seed). Returns people awaiting review."""
    from PIL import Image
    people, places = undesigned(s); bible = load_bible(s); takes = read(s.root / 'designs/takes.json', {}); folder = s.root / 'designs/pending'
    seed = lambda key: int(sha(f'{key}/{takes.get(key, 0)}'.encode())[:8], 16)
    for key in places:
        say('stage', text=f"Painting location: {bible['locations'][key]['name']}")
        data = png_bytes(paint(PLACE + bible['locations'][key]['description'], seed(key)).convert('RGB').resize((512, 640))); name = f'assets/scenes/{key}-v1.png'; atomic(s.root / name, data)
        manifest = scene_manifest(s)[0]; manifest['scenes'][key] = {'file': name, 'sha256': sha(data), 'version': 'v1', 'motion_region': {'x': 25, 'y': 45, 'width': 50, 'height': 25, 'kind': 'motes'}}
        atomic(s.root / 'scenes.json', canonical(manifest))
    who = bible['characters']; edit = None
    def front(key):
        if key in cast_ids(s): return s.root / read(s.root / 'assets/identity.json', {})['characters'][key]['front']['file']
        return folder / f'{key}-front.png'
    for key in people:
        if 'base' not in who[key] and not front(key).exists(): say('stage', text=f"Designing {who[key]['name']}"); atomic(front(key), png_bytes(paint(SHEET + who[key]['appearance'], seed(key)).convert('RGB')))
    for key in people:
        steps = [('front', OUTFIT + who[key]['appearance'], front(who[key]['base']))] if 'base' in who[key] else []
        for view, prompt, source in steps + [(v, VIEWS[v], front(key)) for v in VIEWS]:
            path = folder / f'{key}-{view}.png'
            if path.exists(): continue
            edit = edit or make_edit(); say('stage', text=f"Drawing {who[key]['name']}, {view} view")
            with Image.open(source) as im: atomic(path, png_bytes(edit(prompt, im.convert('RGB'), seed(key)).convert('RGB')))
    if auto and people: approve_characters(s, people); return []
    return people


# ---- draw ------------------------------------------------------------------------------------------------
def draw_chapter(s, chapter, url, manifest, digest, auto):
    """'done', 'review' (waiting for a person) or 'held' (set aside with a reason)."""
    look = lambda: s.db.execute('SELECT state,candidate_digest,approved_digest FROM chapters WHERE id=?', (chapter,)).fetchone()
    def hold(why): s.db.execute("UPDATE chapters SET state='blocked',reason=? WHERE id=? AND state!='done'", (str(why)[:500], chapter))
    row = look()
    if row['state'] == 'done': return 'done'
    if not row['approved_digest'] and not row['candidate_digest']:
        s.unblock(chapter)
        failed = {} # tries per picture, so one stubborn picture cannot use up the others' chances
        while True:
            try: prepare_auto_chapter(s, chapter, image_worker_url=url, scene_manifest=manifest, scene_digest=digest, image_timeout=300); break
            except SceneRefused as e:
                failed[e.scene] = failed.get(e.scene, 0) + 1
                path = s.root / 'storyboards' / f'{chapter:04}.json'; board = json.loads(path.read_text(encoding='utf-8')); scene = board['scenes'][e.scene - 1]; light = 'Panel light' in str(e) and not scene.get('any_light')
                if failed[e.scene] >= TAKES and not light: hold(e); return 'held'
                scene['take'] = (scene.get('take', 0) + 1) % 100
                if light: scene['any_light'] = True # the strict tries failed: take the nearest picture rather than lose the chapter
                atomic(path, canonical(board)); say('note', text=f"Chapter {chapter}, picture {e.scene}: " + ('the light did not match its place; using the closest picture' if light else f'{e}. Trying again'))
            except (ValueError, KeyError, TypeError) as e:
                if look()['candidate_digest']: break # drawn and saved; it only lacks a reviewer
                hold(e); return 'held'
    if not look()['approved_digest']:
        hold('Drawn; waiting for your review')
        if not auto: return 'review'
        try: library.approve_chapter(s, chapter, review='automatic checks only')
        except (ValueError, OSError) as e: hold(e); return 'held'
    s.unblock(chapter); result = s.run_once(chapter=chapter)
    return 'done' if result == 'done' else 'held'


# ---- processes -------------------------------------------------------------------------------------------
def art_tools():
    """Words-to-picture first, then picture-to-picture; the first is dropped before the second loads."""
    import os
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    import openvino_genai as genai
    from PIL import Image
    held = {}
    def paint(prompt, seed):
        if 'pipe' not in held: held['pipe'] = genai.Text2ImagePipeline(str(ART_MODEL), 'GPU', CACHE_DIR=str(HERE / 'models/openvino-cache'))
        return Image.fromarray(held['pipe'].generate(prompt, width=512, height=640, num_inference_steps=4, rng_seed=seed).data[0])
    def make_edit():
        from flux_ref_worker import build_generator
        held.clear(); gc.collect(); run = build_generator(ART_MODEL, 'GPU'); return lambda prompt, image, seed: run(prompt, [image], seed)
    return paint, make_edit


def stage(*args):
    """Run one stage in its own process and pass its events through."""
    p = subprocess.Popen([sys.executable, str(HERE / 'pipeline.py'), *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
    tail = ''
    for line in p.stdout:
        if line.startswith('{"event"'): print(line, end='', flush=True)
        elif line.strip(): tail = line.strip()
    if p.wait(): raise RuntimeError(tail or f'The {args[0]} step stopped unexpectedly')


def persist(job, tries=3):
    """A step can fail for a passing reason, such as memory still held by another program. Try again before giving up."""
    for n in range(1, tries + 1):
        try: return job()
        except RuntimeError as e:
            if n == tries: raise
            say('note', text=f'{e}. Trying again ({n + 1} of {tries})'); time.sleep(PAUSE * n)


def start_worker(root, digest):
    port = PORT # finished pictures are saved under the worker's address, so keep the same one between runs
    with socket.socket() as k:
        try: k.bind(('127.0.0.1', port))
        except OSError as e: raise RuntimeError(f'Another program is using port {port}. Close it, or another copy of this app, and press Resume') from e
    log = open(root / 'picture-worker.log', 'w', encoding='utf-8')
    w = subprocess.Popen([sys.executable, str(HERE / 'flux_ref_worker.py'), '--project', str(root), '--model-dir', str(ART_MODEL), '--model-manifest', str(HERE / 'examples/flux-upstream-inventory.json'), '--scene-manifest', str(root / 'scenes.json'), '--scene-sha256', digest, '--device', 'GPU', '--port', str(port), '--enable-local-worker'], stdout=log, stderr=subprocess.STDOUT); log.close()
    end = time.time() + 400
    while time.time() < end and w.poll() is None:
        with socket.socket() as k:
            k.settimeout(1)
            if k.connect_ex(('127.0.0.1', port)) == 0: return w, f'http://127.0.0.1:{port}/render'
        time.sleep(1)
    stop(w); raise RuntimeError('The picture model did not start: ' + ((root / 'picture-worker.log').read_text(encoding='utf-8', errors='replace').strip().splitlines() or ['no message'])[-1])


def stop(w):
    if sys.platform == 'win32' and w.poll() is None: subprocess.run(['taskkill', '/PID', str(w.pid), '/T', '/F'], capture_output=True) # a venv python is a launcher with a child
    elif w.poll() is None: w.kill()
    w.wait()


def guard(root, allow_battery):
    if shutil.disk_usage(root).free < MIN_DISK_GB * 1e9: return 'Stopped: less than 5 GB of disk space is left'
    if not allow_battery and ac_connected() is False: return 'Stopped: the laptop is running on battery'


def stay_awake():
    """Ask Windows not to sleep while this process lives. No setting is changed; it ends with the process."""
    if sys.platform == 'win32': import ctypes; ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)


def run(root, first, last, auto, allow_battery):
    s = library.open_novel(root); stay_awake(); flag = ['--auto'] if auto else []
    try:
        with s.exclusive_worker():
            for n in library.publish(s): say('published', chapter=n)
            work = todo(s, first, last)
            for i in range(0, len(work), BATCH):
                batch = work[i:i + BATCH]; why = guard(root, allow_battery)
                if why: say('stopped', text=why); return 1
                board = lambda n: s.root / 'storyboards' / f'{n:04}.json'
                if any(not board(n).exists() for n in batch): say('stage', text=f'Planning chapters {batch[0]}-{batch[-1]}'); persist(lambda: stage('plan', root, '--chapters', ','.join(map(str, batch))))
                if any(undesigned(s)): persist(lambda: stage('design', root, *flag))
                people = undesigned(s)[0]
                if people: say('review', characters=people, text='New characters are waiting for your approval'); return 0
                ready = [n for n in batch if board(n).exists()]; manifest, digest = scene_manifest(s); waiting = []
                if not ready: continue
                say('stage', text='Starting the picture model'); w, url = persist(lambda: start_worker(root, digest))
                try:
                    for n in ready:
                        why = guard(root, allow_battery)
                        if why: say('stopped', text=why); return 1
                        say('chapter', chapter=n, pictures=len(json.loads(board(n).read_text(encoding='utf-8'))['scenes'])); t = time.time()
                        for turn in range(1, TAKES + 1):
                            try: result = draw_chapter(s, n, url, manifest, digest, auto); break
                            except (OSError, http.client.HTTPException) as e: # the picture model died or hung; finished pictures are saved
                                stop(w)
                                if turn == TAKES: s.db.execute("UPDATE chapters SET state='blocked',reason=? WHERE id=? AND state!='done'", (f'The picture model kept stopping: {e}'[:500], n)); result = 'held'
                                else: say('note', text=f'The picture model stopped ({e}). Starting it again')
                                w, url = persist(lambda: start_worker(root, digest))
                        say(result, chapter=n, seconds=round(time.time() - t))
                        if result == 'review': waiting.append(n)
                        for k in library.publish(s): say('published', chapter=k)
                finally: stop(w)
                if waiting: say('review', chapters=waiting, text='Chapters are waiting for your approval'); return 0
            say('finished', text='All selected chapters are finished or set aside'); return 0
    finally: s.close()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('command', choices=['run', 'plan', 'design']); p.add_argument('project', type=Path); p.add_argument('--first', type=int, default=1); p.add_argument('--last', type=int, default=10**6)
    p.add_argument('--chapters', default=''); p.add_argument('--auto', action='store_true', help='finish chapters without a person looking at them'); p.add_argument('--allow-battery', action='store_true'); a = p.parse_args(argv)
    try:
        if a.command == 'run': return run(a.project, a.first, a.last, a.auto, a.allow_battery)
        s = library.open_novel(a.project)
        try:
            if a.command == 'design': design(s, *art_tools(), a.auto); return 0
            from planner import local_model
            chapters = [int(x) for x in a.chapters.split(',')]
            held = plan_chapters(s, chapters, local_model(TEXT_MODEL), lambda n, state, detail: say('stage', text=f'Chapter {n} {state}'))['held']
            for n, why in held.items(): s.db.execute("UPDATE chapters SET state='blocked',reason=? WHERE id=? AND state='queued'", (why[:500], n)); say('held', chapter=n)
            return 0
        finally: s.close()
    except (OSError, ValueError, RuntimeError, KeyError) as e: say('error', text=f'{e}'); print(e, file=sys.stderr); return 2


if __name__ == '__main__': utf8_console(); raise SystemExit(main())
