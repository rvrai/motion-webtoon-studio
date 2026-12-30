"""A storyboard names each scene's location, cast and action; it can never change the story text."""
import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from studio import Studio, atomic, canonical, sha
import library, local_engine
from local_engine import create_identity, lock_identity, prepare_auto_chapter, png_bytes
from flux_ref_worker import render_request

COLORS = {'hair': '#252738', 'skin': '#E9AD87', 'clothing': '#EAA849', 'accessory': '#68CFC7'}
URL = 'http://127.0.0.1:9/render'


class Storyboard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.s = Studio(self.tmp.name)
        self.s.import_story('Chapter 1\nMira waited.\n\n"Run!"\n\nThe wall fell.'); self.s.setmeta('scenes_per_chapter', 2)
        create_identity(self.s, {'characters': {'mira': {'name': 'Mira', **COLORS}, 'cop': {'name': 'Old policeman', **COLORS}}}); lock_identity(self.s)
        plate = png_bytes(Image.new('RGB', (256, 320), '#336688')); atomic(self.s.root / 'assets/scenes/vault.png', plate)
        self.manifest = {'scenes': {'vault': {'file': 'assets/scenes/vault.png', 'sha256': sha(plate), 'version': 'v1', 'motion_region': {'x': 60, 'y': 55, 'width': 30, 'height': 20, 'kind': 'mist'}}}}
        self.digest = sha(canonical(self.manifest)); self.sent = []; self.prompts = []

    def tearDown(self):
        self.s.close(); self.tmp.cleanup()

    def board(self, *scenes): atomic(self.s.root / 'storyboards' / '0001.json', canonical({'scenes': list(scenes)}))

    def draw(self):
        def artist(prompt, refs, seed): self.prompts.append(prompt); return Image.new('RGB', (512, 640), (90 + len(self.prompts), 100, 110))
        def worker(url, req, **k): self.sent.append(req); return render_request(req, self.s.root, self.manifest, self.digest, artist)
        with patch.object(local_engine, 'request_local_json', worker):
            try: prepare_auto_chapter(self.s, 1, image_worker_url=URL, scene_manifest=self.manifest, scene_digest=self.digest)
            except ValueError as e: self.assertIn('review and approve', str(e))
        return json.loads(next((self.s.root / 'candidates').glob('0001-*.json')).read_text(encoding='utf-8'))

    def test_scenes_use_their_named_location_cast_and_action(self):
        self.board({'location': 'vault', 'characters': ['cop', 'mira'], 'direction': 'The policeman leans over Mira.', 'camera': 'medium', 'mood': 'tense'},
                   {'location': 'vault', 'characters': [], 'direction': 'The empty room goes dark.', 'camera': 'wide', 'mood': 'sad'})
        candidate = self.draw()
        self.assertEqual([(r['scene'], sorted(r['subjects']), r['camera'], r['mood']) for r in self.sent], [('vault', ['cop', 'mira'], 'medium', 'tense'), ('vault', [], 'wide', 'sad')])
        self.assertIn('The policeman leans over Mira.', self.prompts[0]); self.assertIn('Nobody is present', self.prompts[1])
        self.assertEqual([b['text'] for p in candidate['pages'] for b in p['dialogue']], ['Mira waited.', 'Run!', 'The wall fell.'])

    def test_named_speakers_reach_the_page_and_must_match(self):
        scene = {'location': 'vault', 'characters': ['mira'], 'direction': 'She shouts.', 'camera': 'medium', 'mood': 'tense'}; self.board({**scene, 'speakers': ['mira']}, scene)
        self.assertEqual([(b['speaker'], b['text']) for p in self.draw()['pages'] for b in p['dialogue']], [('narrator', 'Mira waited.'), ('mira', 'Run!'), ('narrator', 'The wall fell.')])

    def test_wrong_number_of_speakers_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'speakers'): local_engine.spoken_by([{'speaker': 'voice', 'text': 'Hi'}], ['mira', 'cop'])

    def test_finished_pictures_survive_a_failure_and_are_not_redrawn(self):
        scene = {'location': 'vault', 'characters': ['mira'], 'direction': 'She waits.', 'camera': 'wide', 'mood': 'calm'}; self.board(scene, {**scene, 'direction': 'She runs.'})
        drawn = []; broken = [True]
        def artist(prompt, refs, seed): return Image.new('RGB', (512, 640), (90 + len(drawn), 100, 110))
        def worker(url, req, **k):
            if 'runs' in req['beat'] and broken[0]: raise ValueError('laptop went to sleep')
            drawn.append(req['beat']); return render_request(req, self.s.root, self.manifest, self.digest, artist)
        def go():
            with patch.object(local_engine, 'request_local_json', worker), self.assertRaises(ValueError) as e: prepare_auto_chapter(self.s, 1, image_worker_url=URL, scene_manifest=self.manifest, scene_digest=self.digest)
            return str(e.exception)
        self.assertIn('sleep', go()); broken[0] = False; self.assertIn('review and approve', go())
        self.assertEqual(drawn, ['She waits.', 'She runs.'])
        self.assertEqual(len(list((self.s.root / 'cache/0001').glob('*.json'))), 2) # kept until approval so one page can be redrawn
        self.s.db.execute("UPDATE chapters SET state='blocked' WHERE id=1"); library.approve_chapter(self.s, 1); self.assertEqual(list((self.s.root / 'cache').rglob('*.json')), [])

    def test_redraw_changes_only_the_chosen_page(self):
        scene = {'location': 'vault', 'characters': [], 'direction': 'Dust falls.', 'camera': 'wide', 'mood': 'calm'}; self.board(scene, {**scene, 'direction': 'Rain falls.'})
        first = self.draw(); self.s.db.execute("UPDATE chapters SET state='blocked' WHERE id=1"); self.sent.clear(); seeds = []
        library.redraw(self.s, 1, {2: 'Snow falls.'})
        self.assertEqual(self.s.db.execute('SELECT state,candidate_digest FROM chapters WHERE id=1').fetchone()[:], ('queued', None))
        for f in (self.s.root / 'candidates').glob('*'): f.unlink()
        second = self.draw(); self.assertEqual([r['beat'] for r in self.sent], ['Snow falls.'])
        self.assertEqual(first['pages'][0], second['pages'][0]); self.assertNotEqual(first['pages'][1]['layers'], second['pages'][1]['layers'])

    def test_redraw_without_new_words_uses_a_new_seed(self):
        scene = {'location': 'vault', 'characters': [], 'direction': 'Dust falls.', 'camera': 'wide', 'mood': 'calm'}; seeds = []
        def artist(prompt, refs, seed): seeds.append(seed); return Image.new('RGB', (512, 640), (90, 100, 110))
        identity = json.loads((self.s.root / 'assets/identity.json').read_text(encoding='utf-8'))
        base = {'schema': 'motion-webtoon-image-v1', 'width': 720, 'height': 900, 'scene': 'vault', 'camera': 'wide', 'beat': 'Dust falls.', 'identity_digest': sha(canonical(identity)), 'subjects': {}}
        for extra in ({}, {'take': 1}, {'take': 1}): render_request({**base, 'width': local_engine.W, 'height': local_engine.H, **extra}, self.s.root, self.manifest, self.digest, artist)
        self.assertNotEqual(seeds[0], seeds[1]); self.assertEqual(seeds[1], seeds[2])

    def test_redraw_is_refused_for_wrong_page_or_finished_chapter(self):
        scene = {'location': 'vault', 'characters': [], 'direction': 'Dust falls.', 'camera': 'wide', 'mood': 'calm'}; self.board(scene, scene); self.draw()
        with self.assertRaisesRegex(ValueError, 'waiting for review'): library.redraw(self.s, 1, {1: None})
        self.s.db.execute("UPDATE chapters SET state='blocked' WHERE id=1")
        with self.assertRaisesRegex(ValueError, 'page'): library.redraw(self.s, 1, {3: None})

    def test_damaged_saved_picture_is_redrawn(self):
        scene = {'location': 'vault', 'characters': [], 'direction': 'Dust falls.', 'camera': 'wide', 'mood': 'calm'}; self.board(scene, scene)
        req = {}
        with patch.object(local_engine, 'request_local_json', side_effect=lambda u, r, **k: req.update(r) or (_ for _ in ()).throw(ValueError('stop'))), self.assertRaises(ValueError):
            prepare_auto_chapter(self.s, 1, image_worker_url=URL, scene_manifest=self.manifest, scene_digest=self.digest)
        atomic(self.s.root / 'cache/0001' / (local_engine.picture_key(URL, req, self.manifest) + '.json'), b'{"schema":"broken"')
        self.assertEqual(len(self.draw()['pages']), 2)

    def test_storyboard_that_does_not_fit_is_refused_before_drawing(self):
        good = {'location': 'vault', 'characters': [], 'direction': 'x', 'camera': 'wide', 'mood': 'calm'}
        for board in ([good], [good, {**good, 'location': 'moon'}], [good, {**good, 'characters': ['nobody']}], [good, {**good, 'camera': 'up'}], [good, {**good, 'mood': 'odd'}], [good, {**good, 'direction': 'x' * 501}]):
            self.board(*board)
            with self.subTest(board[-1]), self.assertRaisesRegex(ValueError, 'Storyboard'):
                with patch.object(local_engine, 'request_local_json', side_effect=AssertionError('must not draw')):
                    prepare_auto_chapter(self.s, 1, image_worker_url=URL, scene_manifest=self.manifest, scene_digest=self.digest)


if __name__ == '__main__':
    unittest.main()
