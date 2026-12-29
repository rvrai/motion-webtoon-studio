"""One folder per novel, parts of 10-20 chapters, every page a looping GIF with readable dialogue."""
import io, json, random, tempfile, unittest
from pathlib import Path
from PIL import Image, ImageChops
import library
from library import add_novel, open_novel, publish, bubble_strip, part_ranges
from local_engine import create_identity, lock_identity, auto_run

COLORS = {'hair': '#252738', 'skin': '#E9AD87', 'clothing': '#EAA849', 'accessory': '#68CFC7'}


class Parts(unittest.TestCase):
    def test_parts_hold_ten_to_twenty_chapters_and_cover_the_book_once(self):
        self.assertEqual(part_ranges(45, 20), [(1, 20), (21, 40), (41, 45)])
        self.assertEqual(part_ranges(12, 10), [(1, 10), (11, 12)])
        for size in (9, 21):
            with self.assertRaises(ValueError): part_ranges(45, size)


class Bubbles(unittest.TestCase):
    def test_strip_grows_so_long_dialogue_is_never_clipped(self):
        short = bubble_strip([{'speaker': 'Mira', 'text': 'Run!'}]); long = bubble_strip([{'speaker': 'Mira', 'text': 'Run to the bridge now. ' * 20}])
        self.assertGreater(long.height, short.height * 3)
        for strip in (short, long):
            edge = strip.crop((0, strip.height - 8, strip.width, strip.height))
            self.assertEqual(len(edge.getcolors()), 1, 'nothing may touch the bottom edge')

    def test_unnamed_speech_has_no_empty_name_line(self):
        self.assertLess(bubble_strip([{'speaker': '', 'text': 'Run!'}]).height, bubble_strip([{'speaker': 'Mira', 'text': 'Run!'}]).height)

    def test_unbroken_text_is_wrapped_inside_the_page(self):
        strip = bubble_strip([{'speaker': 'Mira', 'text': 'A' * 200}])
        self.assertEqual(len(strip.crop((strip.width - 12, 0, strip.width, strip.height)).getcolors()), 1)

    def test_script_that_cannot_be_shaped_is_held_not_garbled(self):
        if library.can_shape(): self.skipTest('this Pillow build shapes complex scripts')
        with self.assertRaisesRegex(ValueError, 'Hindi'): bubble_strip([{'speaker': 'मीरा', 'text': 'भागो'}])


class PaintedScene(unittest.TestCase):
    def setUp(self):
        rng = random.Random(1); art = Image.new('RGB', (90, 112)); art.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(90 * 112)])
        out = io.BytesIO(); art.resize((720, 900)).save(out, 'PNG'); self.files = {'a.png': out.getvalue()}
        self.page = {'layers': [{'src': 'media/a.png', 'motion': 'none', 'alt': ''}], 'dialogue': []}

    def test_full_painting_gets_a_looping_camera_move_that_never_shows_an_edge(self):
        with Image.open(io.BytesIO(library.page_gif(self.page, self.files)[0])) as gif:
            frames = []
            for i in range(gif.n_frames): gif.seek(i); frames.append(gif.convert('RGB').copy())
        self.assertIsNotNone(ImageChops.difference(frames[0], frames[len(frames) // 2]).getbbox())
        for corner in ((0, 0), (719, 0), (0, 899), (719, 899)):
            for f in frames: self.assertGreater(sum(abs(a - b) for a, b in zip(f.getpixel(corner), (0x10, 0x14, 0x1d))), 0)


class Library(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name) / 'Library'; self.open = []

    def tearDown(self):
        for s in self.open: s.close()
        self.tmp.cleanup()

    def novel(self, name, chapters=1, **kw):
        story = Path(self.tmp.name) / 'story.txt'
        story.write_text('\n\n'.join(f'Chapter {i}\nMira: Hello {i}!' for i in range(1, chapters + 1)), encoding='utf-8')
        s = open_novel(add_novel(self.root, story, title=name, **kw)); self.open.append(s)
        create_identity(s, {'characters': {'mira': {'name': 'Mira', **COLORS}}}); lock_identity(s); return s

    def draw(self, s):
        self.assertEqual(auto_run(s, once=True, min_ram_gb=0, allow_battery=True), 'done')

    def test_each_novel_gets_its_own_safe_folder(self):
        a = self.novel('Solo: Rising? / Dawn'); b = self.novel('CON')
        self.assertEqual({a.root.parent, b.root.parent}, {self.root.resolve()}); self.assertNotEqual(a.root, b.root)
        self.assertTrue(a.root.name.startswith('Solo'))
        with self.assertRaisesRegex(ValueError, 'already'): self.novel('CON')

    def test_chapter_lands_in_its_part_as_moving_gif_with_still_dialogue(self):
        s = self.novel('Moon', chapters=11, part_size=10); self.draw(s)
        self.assertEqual(publish(s), [1])
        chapter = s.root / 'Webtoon' / 'Part 01 (Chapters 1-10)' / 'Chapter 0001'
        self.assertEqual(sorted(p.name for p in chapter.iterdir()), ['chapter.json', 'index.html', 'page-001.gif'])
        with Image.open(chapter / 'page-001.gif') as gif:
            self.assertEqual(gif.info['loop'], 0); self.assertGreaterEqual(gif.n_frames, 8)
            frames = []
            for i in range(gif.n_frames): gif.seek(i); frames.append(gif.convert('RGB').copy())
        art = (0, 0, 720, 900); text = (0, 900, 720, frames[0].height)
        self.assertTrue(any(ImageChops.difference(frames[0].crop(art), f.crop(art)).getbbox() for f in frames[1:]))
        self.assertTrue(all(ImageChops.difference(frames[0].crop(text), f.crop(text)).getbbox() is None for f in frames[1:]))

    def test_publish_is_resumable_and_repairs_damage_without_redoing_good_work(self):
        s = self.novel('Moon', chapters=2); self.draw(s); self.draw(s); self.assertEqual(publish(s), [1, 2])
        self.assertEqual(publish(s), [])
        page = next((s.root / 'Webtoon').rglob('Chapter 0002')) / 'page-001.gif'; good = page.read_bytes(); page.write_bytes(good[:100])
        self.assertEqual(publish(s), [2]); self.assertEqual(page.read_bytes(), good)

    def test_chapter_waiting_for_review_is_published_only_after_approval(self):
        s = self.novel('Moon')
        with self.assertRaisesRegex(ValueError, 'waiting'): library.approve_chapter(s, 1)
        import local_engine; real = local_engine.Studio.approve_plan
        def held(*a, **k): raise ValueError('review needed')
        local_engine.Studio.approve_plan = held
        try: self.assertEqual(auto_run(s, once=True, min_ram_gb=0, allow_battery=True), 'blocked')
        finally: local_engine.Studio.approve_plan = real
        self.assertEqual(publish(s), []); library.approve_chapter(s, 1)
        self.assertEqual(auto_run(s, once=True, min_ram_gb=0, allow_battery=True), 'done'); self.assertEqual(publish(s), [1])

    def test_part_size_is_validated_and_fixed_for_the_novel(self):
        with self.assertRaises(ValueError): self.novel('Bad', part_size=30)
        self.assertFalse((self.root / 'Bad').exists())
        s = self.novel('Good', part_size=15); self.assertEqual(s.meta('part_size'), '15'); self.assertEqual(s.meta('scenes_per_chapter'), '14')
        with self.assertRaises(ValueError): self.novel('Many', scenes=99)


if __name__ == '__main__':
    unittest.main()
