"""New characters may join a locked cast; anyone already approved can never change."""
import json, tempfile, unittest
from pathlib import Path
from PIL import Image
from studio import Studio
from local_engine import create_identity, extend_identity, identity, lock_identity

COLORS = {'hair': '#252738', 'skin': '#E9AD87', 'clothing': '#EAA849', 'accessory': '#68CFC7'}


class IdentityGrowth(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.s = Studio(Path(self.tmp.name) / 'p'); self.art = Path(self.tmp.name) / 'art'; self.art.mkdir()
        self.draw('mira', 'red'); create_identity(self.s, {'characters': {'mira': {'name': 'Mira', **COLORS}}}, self.art); self.first = lock_identity(self.s)

    def tearDown(self): self.s.close(); self.tmp.cleanup()

    def draw(self, cid, color):
        for view in ('front', 'side', 'back'): Image.new('RGB', (64, 64), color).save(self.art / f'{cid}-{view}.png')

    def test_added_character_is_locked_and_the_old_one_is_untouched(self):
        before = identity(self.s)['characters']['mira']; self.draw('cop', 'blue'); self.draw('mira', 'green')
        extend_identity(self.s, {'characters': {'cop': {'name': 'Cop', **COLORS}}}, self.art)
        after = identity(self.s)['characters']; self.assertEqual(after['mira'], before); self.assertEqual(sorted(after), ['cop', 'mira'])
        self.assertNotEqual(self.s.meta('identity_digest'), self.first)

    def test_existing_id_or_name_or_missing_art_is_refused_and_nothing_changes(self):
        self.draw('mira2', 'blue'); saved = (self.s.root / 'assets/identity.json').read_bytes()
        for spec in ({'mira': {'name': 'Other', **COLORS}}, {'mira2': {'name': 'MIRA', **COLORS}}, {'ghost': {'name': 'Ghost', **COLORS}}):
            with self.subTest(spec=list(spec)), self.assertRaises(ValueError): extend_identity(self.s, {'characters': spec}, self.art)
        self.assertEqual((self.s.root / 'assets/identity.json').read_bytes(), saved); self.assertEqual(self.s.meta('identity_digest'), self.first)

    def test_tampered_cast_cannot_be_extended(self):
        self.draw('cop', 'blue'); p = self.s.root / 'assets/identity.json'; d = json.loads(p.read_text(encoding='utf-8')); d['characters']['mira']['name'] = 'Changed'; p.write_text(json.dumps(d), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'not locked or changed'): extend_identity(self.s, {'characters': {'cop': {'name': 'Cop', **COLORS}}}, self.art)

    def test_interruption_between_file_and_lock_is_recovered(self):
        from unittest.mock import patch
        self.draw('cop', 'blue'); spec = {'characters': {'cop': {'name': 'Cop', **COLORS}}}; real = self.s.setmeta
        def crash(key, value):
            if key == 'identity_digest': raise KeyboardInterrupt
            return real(key, value)
        with patch.object(self.s, 'setmeta', crash), self.assertRaises(KeyboardInterrupt): extend_identity(self.s, spec, self.art)
        extend_identity(self.s, spec, self.art); self.assertEqual(sorted(identity(self.s)['characters']), ['cop', 'mira'])

    def test_a_long_novel_can_have_more_than_twelve_characters(self):
        for i in range(14):
            cid = f'c{chr(97 + i)}'; self.draw(cid, 'blue'); extend_identity(self.s, {'characters': {cid: {'name': f'Person {i}', **COLORS}}}, self.art)
        self.assertEqual(len(identity(self.s)['characters']), 15)


if __name__ == '__main__':
    unittest.main()
