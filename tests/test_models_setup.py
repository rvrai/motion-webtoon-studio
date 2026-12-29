"""Models travel as checksummed parts small enough for a GitHub release, and a damaged part is never installed."""
import hashlib, json, tempfile, unittest
from pathlib import Path
import models_setup as m


class Models(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.root = Path(t.name); self.src = self.root / 'src'; (self.src / 'Tiny/sub').mkdir(parents=True)
        big = bytes(range(256)) * 40; files = {'sub/big.bin': big, 'config.json': b'{}'}
        for n, d in files.items(): (self.src / 'Tiny' / n).write_bytes(d)
        inv = {'files': {'sub/big.bin': {'size': len(big), 'digest': hashlib.sha256(big).hexdigest()}, 'config.json': {'size': 2, 'digest': hashlib.sha1(b'blob 2\0{}').hexdigest()}}}
        self.inventory = self.root / 'tiny.json'; self.inventory.write_text(json.dumps(inv)); self.models = {'Tiny': self.inventory}; self.parts = self.root / 'parts'; self.out = self.root / 'models'

    def pack(self): return m.pack(self.src, self.parts, self.models, size=3000)

    def test_round_trip_in_small_parts(self):
        parts = self.pack(); self.assertGreater(len(parts), 2); self.assertTrue(all(p.stat().st_size <= 3000 for p in parts))
        self.assertEqual(m.install(self.parts, self.out, self.models), ['Tiny']); self.assertEqual((self.out / 'Tiny/sub/big.bin').read_bytes(), (self.src / 'Tiny/sub/big.bin').read_bytes()); self.assertEqual(m.missing(self.out, self.models), [])

    def test_damaged_part_is_refused_and_nothing_is_installed(self):
        p = self.pack()[1]; d = bytearray(p.read_bytes()); d[50] ^= 1; p.write_bytes(d)
        with self.assertRaisesRegex(ValueError, p.name): m.install(self.parts, self.out, self.models)
        self.assertFalse((self.out / 'Tiny').exists())

    def test_absent_part_is_named(self):
        p = self.pack()[2]; p.unlink()
        with self.assertRaisesRegex(ValueError, p.name): m.install(self.parts, self.out, self.models)

    def test_changed_model_is_not_packed(self):
        (self.src / 'Tiny/config.json').write_bytes(b'[]')
        with self.assertRaisesRegex(ValueError, 'config.json'): self.pack()

    def test_good_model_is_left_alone(self):
        self.pack(); m.install(self.parts, self.out, self.models); self.assertEqual(m.install(self.parts, self.out, self.models), [])


if __name__ == '__main__':
    unittest.main()
