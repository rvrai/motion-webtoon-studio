"""Real character art and a written appearance can define a locked identity."""
import tempfile, unittest
from pathlib import Path
from PIL import Image
from studio import Studio, canonical, sha
from local_engine import W, H, create_identity, lock_identity, png_bytes
from flux_ref_worker import render_request

MIRA = {'name': 'Mira', 'hair': '#252738', 'skin': '#BA8762', 'clothing': '#C68B35', 'accessory': '#325E50'}


class IdentityArt(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.s = Studio(Path(self.tmp.name) / 'p'); self.art = Path(self.tmp.name) / 'art'; self.art.mkdir()
        for view, color in (('front', '#aa0000'), ('side', '#00aa00'), ('back', '#0000aa')): Image.new('RGB', (200, 400), color).save(self.art / f'mira-{view}.png')

    def tearDown(self):
        self.s.close(); self.tmp.cleanup()

    def test_supplied_art_becomes_the_reference(self):
        out = create_identity(self.s, {'characters': {'mira': MIRA}}, self.art)
        with Image.open(self.s.root / out['characters']['mira']['front']['file']) as im: self.assertEqual(im.convert('RGB').getpixel((5, 5)), (170, 0, 0))

    def test_missing_view_is_refused_before_anything_is_saved(self):
        (self.art / 'mira-back.png').unlink()
        with self.assertRaisesRegex(ValueError, 'mira-back'): create_identity(self.s, {'characters': {'mira': MIRA}}, self.art)
        self.assertFalse((self.s.root / 'assets').exists())

    def test_appearance_length_is_bounded(self):
        with self.assertRaisesRegex(ValueError, 'Appearance'): create_identity(self.s, {'characters': {'mira': {**MIRA, 'appearance': 'x' * 301}}})

    def test_appearance_reaches_the_image_prompt(self):
        chars = create_identity(self.s, {'characters': {'mira': {**MIRA, 'appearance': 'woman with warm brown skin'}}})['characters']; digest = lock_identity(self.s)
        scene = png_bytes(Image.new('RGB', (256, 320))); (self.s.root / 'assets' / 's.png').write_bytes(scene)
        scenes = {'scenes': {'room': {'file': 'assets/s.png', 'sha256': sha(scene), 'version': 'v1', 'motion_region': {'x': 60, 'y': 55, 'width': 30, 'height': 20, 'kind': 'mist'}}}}
        prompts = []
        def fake(prompt, refs, seed): prompts.append(prompt); return Image.new('RGB', (512, 640))
        render_request({'schema': 'motion-webtoon-image-v1', 'width': W, 'height': H, 'scene': 'room', 'camera': 'wide', 'beat': 'x', 'identity_digest': digest, 'subjects': chars}, self.s.root, scenes, sha(canonical(scenes)), fake)
        self.assertIn('woman with warm brown skin', prompts[0])


if __name__ == '__main__':
    unittest.main()
