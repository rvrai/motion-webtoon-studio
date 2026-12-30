"""The unattended run: plan, design, draw, publish; set problems aside and carry on; resume without repeating."""
import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import library, local_engine, pipeline
from flux_ref_worker import render_request
from studio import atomic, canonical

PERSON = {'appearance': 'grey coat', 'hair': '#111111', 'skin': '#aa8877', 'clothing': '#cc8833', 'accessory': '#225544'}
SCENE = {'location': 'hall', 'characters': ['mira'], 'camera': 'wide', 'mood': 'calm', 'direction': 'She waits.'}


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); story = Path(self.tmp.name) / 'b.txt'
        story.write_text('Chapter 1\nMira waited.\n\nChapter 2\nMira ran.\n\nChapter 3\nMira slept.\n', encoding='utf-8')
        self.root = library.add_novel(Path(self.tmp.name) / 'Library', story, 'Book'); self.s = library.open_novel(self.root)
        atomic(self.root / 'bible.json', canonical({'characters': {'mira': {'name': 'Mira', **PERSON}}, 'locations': {'hall': {'name': 'Hall', 'description': 'stone hall'}}}))
        for n in (1, 2, 3): atomic(self.root / 'storyboards' / f'{n:04}.json', canonical({'cast': ['mira'], 'scenes': [{**SCENE, 'direction': f'She waits {n}.'}]}))
        self.painted = []; self.bad = set(); self.asked = []

    def tearDown(self): self.s.close(); self.tmp.cleanup()

    def paint(self, prompt, seed): self.painted.append(prompt); return Image.new('RGB', (512, 640), (90, 100, 110))
    def edit(self, prompt, image, seed): return self.paint(prompt, seed)

    def draw(self, chapters, auto=True):
        manifest, digest = pipeline.scene_manifest(self.s)
        def worker(url, req, **k):
            self.asked.append((req['beat'], req.get('take', 0)))
            if req['beat'] in self.bad: raise ValueError('Local worker HTTP 422: light')
            return render_request(req, self.root, manifest, digest, lambda p, r, seed: Image.new('RGB', (512, 640), (90, 100, 110)))
        with patch.object(local_engine, 'request_local_json', worker): return [pipeline.draw_chapter(self.s, n, 'http://127.0.0.1:9/render', manifest, digest, auto) for n in chapters]

    def design(self, auto=True): return pipeline.design(self.s, self.paint, lambda: self.edit, auto)

    def test_designs_each_new_person_and_place_once(self):
        self.design(); self.assertEqual(len(self.painted), 4); self.assertIn('stone hall', ' '.join(self.painted)) # front, side, back, hall
        self.design(); self.assertEqual(len(self.painted), 4); self.assertEqual(list(local_engine.identity(self.s)['characters']), ['mira'])

    def test_new_outfit_is_drawn_from_the_approved_person(self):
        self.design(); bible = json.loads((self.root / 'bible.json').read_text(encoding='utf-8')); bible['characters']['mira-rags'] = {**bible['characters']['mira'], 'name': 'Mira (rags)', 'base': 'mira', 'appearance': 'torn tunic'}
        atomic(self.root / 'bible.json', canonical(bible)); self.painted.clear(); edits = []
        def edit(prompt, image, seed): edits.append((prompt, image.getpixel((5, 5)))); return Image.new('RGB', (512, 640), (1, 2, 3))
        pipeline.design(self.s, self.paint, lambda: edit, True)
        self.assertEqual(self.painted, []); self.assertIn('torn tunic', edits[0][0]); self.assertEqual(edits[0][1], (90, 100, 110)); self.assertEqual(edits[1][1], (1, 2, 3)); self.assertIn('mira-rags', local_engine.identity(self.s)['characters'])

    def test_finished_chapters_are_published(self):
        self.design(); self.assertEqual(self.draw([1, 2]), ['done', 'done']); library.publish(self.s)
        self.assertEqual(len(list(self.root.rglob('page-001.gif'))), 2)

    def test_problem_chapter_is_set_aside_after_new_takes_and_later_ones_continue(self):
        self.design(); self.bad.add('She waits 1.'); self.assertEqual(self.draw([1, 2]), ['held', 'done'])
        self.assertEqual([t for b, t in self.asked if b == 'She waits 1.'], [0, 1, 2]); self.assertEqual(self.s.status()['blocked'][0]['id'], 1)
        self.bad.clear(); self.assertEqual(self.draw([1]), ['done'])

    def test_review_mode_waits_for_a_person(self):
        self.assertEqual(self.design(auto=False), ['mira']); self.assertFalse(self.s.meta('identity_digest'))
        pipeline.approve_characters(self.s, ['mira']); self.assertEqual(self.design(auto=False), [])
        self.assertEqual(self.draw([1], auto=False), ['review']); self.assertEqual(self.draw([1], auto=False), ['review'])
        library.approve_chapter(self.s, 1); self.assertEqual(self.draw([1], auto=False), ['done'])

    def test_preview_shows_finished_pages_without_approving(self):
        self.design(); self.draw([1], auto=False); folder = library.preview(self.s, 1)
        self.assertTrue((folder / 'page-001.gif').is_file()); self.assertTrue((folder / 'index.html').is_file()); self.assertEqual(folder.parent.name, 'Review')
        self.assertIsNone(self.s.db.execute('SELECT approved_digest FROM chapters WHERE id=1').fetchone()[0]); self.assertEqual(list((self.root / 'Webtoon').rglob('*.gif')), [])
        library.approve_chapter(self.s, 1); self.assertFalse(folder.exists())

    def test_unattended_chapters_are_labelled_as_not_reviewed(self):
        self.design(); self.draw([1]); library.publish(self.s); receipt = json.loads(next(self.root.rglob('chapter.json')).read_text(encoding='utf-8'))
        self.assertEqual(receipt['review'], 'automatic checks only')

    def test_redesigning_a_waiting_character_paints_them_again(self):
        self.design(auto=False); n = len(self.painted); pipeline.redesign(self.s, 'mira'); self.design(auto=False); self.assertEqual(len(self.painted), n + 3)

    def test_transient_worker_failure_is_not_blamed_on_the_picture(self):
        self.design(); manifest, digest = pipeline.scene_manifest(self.s)
        with patch.object(local_engine, 'request_local_json', side_effect=ConnectionRefusedError('worker gone')), self.assertRaises(OSError):
            pipeline.draw_chapter(self.s, 1, 'http://127.0.0.1:9/render', manifest, digest, True)
        self.assertEqual(self.s.db.execute('SELECT state FROM chapters WHERE id=1').fetchone()[0], 'queued')

    def test_light_that_never_matches_no_longer_costs_the_chapter(self):
        self.design(); manifest, digest = pipeline.scene_manifest(self.s); asked = []
        def worker(url, req, **k): asked.append(req.get('any_light', False)); return render_request(req, self.root, manifest, digest, lambda p, r, seed: Image.new('RGB', (512, 640), (250, 250, 250)))
        with patch.object(local_engine, 'request_local_json', worker): self.assertEqual(pipeline.draw_chapter(self.s, 1, 'http://127.0.0.1:9/render', manifest, digest, True), 'done')
        self.assertEqual(asked, [False, True])

    def grow(self, name='Tavi', key='tavi'):
        bible = json.loads((self.root / 'bible.json').read_text(encoding='utf-8')); bible['characters'][key] = {'name': name, **PERSON}; bible['locations'][key + '-home'] = {'name': key, 'description': 'a hut'}
        atomic(self.root / 'bible.json', canonical(bible)); self.design()

    def test_finished_pictures_survive_new_people_and_places(self):
        atomic(self.root / 'storyboards/0001.json', canonical({'cast': ['mira'], 'scenes': [{**SCENE, 'direction': 'She waits 1.'}]}))
        self.design(); self.draw([1], auto=False); self.assertEqual(len(self.asked), 1)
        self.s.db.execute("UPDATE chapters SET state='queued',candidate_digest=NULL WHERE id=1"); self.grow() # stopped before the chapter was complete
        self.assertEqual(self.draw([1]), ['done']); self.assertEqual(len(self.asked), 1)

    def test_a_changed_place_is_drawn_again(self):
        self.design(); self.draw([1], auto=False); self.s.db.execute("UPDATE chapters SET state='queued',candidate_digest=NULL WHERE id=1")
        data = local_engine.png_bytes(Image.new('RGB', (512, 640), (80, 90, 100))); atomic(self.root / 'assets/scenes/hall-v1.png', data); m = pipeline.scene_manifest(self.s)[0]; m['scenes']['hall']['sha256'] = pipeline.sha(data); atomic(self.root / 'scenes.json', canonical(m))
        self.draw([1]); self.assertEqual(len(self.asked), 2)

    def test_two_people_with_one_name_get_different_names(self):
        self.design(); self.grow('MIRA', 'mira-two'); names = [c['name'] for c in local_engine.identity(self.s)['characters'].values()]
        self.assertEqual(sorted(names), ['MIRA 2', 'Mira']); self.assertEqual(json.loads((self.root / 'bible.json').read_text(encoding='utf-8'))['characters']['mira-two']['name'], 'MIRA 2')

    def whole_run(self, draw):
        self.design(); starts = []; events = []
        def start(root, digest): starts.append(1); return object(), 'url'
        self.s.close()
        with patch.object(pipeline, 'start_worker', start), patch.object(pipeline, 'stop', lambda w: None), patch.object(pipeline, 'draw_chapter', draw), patch.object(pipeline, 'say', lambda e, **k: events.append((e, k))), patch.object(pipeline, 'PAUSE', 0):
            try: code = pipeline.run(self.root, 1, 3, True, True)
            finally: self.s = library.open_novel(self.root)
        return code, len(starts), events

    def test_picture_model_that_dies_is_started_again(self):
        calls = []
        def draw(s, n, *a):
            calls.append(n)
            if calls == [1]: raise ConnectionResetError('gone')
            return 'done'
        code, starts, events = self.whole_run(draw); self.assertEqual((code, starts, calls), (0, 2, [1, 1, 2, 3]))

    def test_chapter_that_always_kills_the_model_is_set_aside(self):
        def draw(s, n, *a):
            if n == 1: raise ConnectionResetError('gone')
            return 'done'
        code, starts, events = self.whole_run(draw); self.assertEqual(code, 0); self.assertIn(('held', 1), [(e, k.get('chapter')) for e, k in events]); self.assertIn(('done', 3), [(e, k.get('chapter')) for e, k in events])
        self.assertEqual(self.s.db.execute('SELECT state FROM chapters WHERE id=1').fetchone()[0], 'blocked')

    def test_failed_step_is_tried_again_before_giving_up(self):
        with patch.object(pipeline, 'PAUSE', 0), patch.object(pipeline, 'say', lambda *a, **k: None):
            left = [RuntimeError('a'), RuntimeError('b')]
            def flaky():
                if left: raise left.pop()
                return 7
            self.assertEqual(pipeline.persist(flaky), 7)
            def broken(): raise RuntimeError('always')
            with self.assertRaisesRegex(RuntimeError, 'always'): pipeline.persist(broken)

    def test_work_list_skips_finished_chapters(self):
        self.design(); self.draw([1]); self.assertEqual(pipeline.todo(self.s, 1, 3), [2, 3]); self.assertEqual(pipeline.todo(self.s, 3, 99), [3])


if __name__ == '__main__':
    unittest.main()
