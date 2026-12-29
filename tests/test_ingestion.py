"""Regressions for realistic novel text. No source text may be lost, merged or misattributed."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from PIL import Image
from studio import Studio, split_story, canonical, sha
from local_engine import create_identity, lock_identity, auto_run, source_beats, scene_for, local_layout, panel_layer, W, H
from openvino_image_worker import make_response

ROOT = Path(__file__).resolve().parent.parent
COLORS = {'hair': '#252738', 'skin': '#E9AD87', 'clothing': '#EAA849', 'accessory': '#68CFC7'}
CAST = {'mira': {'name': 'Mira'}, 'al': {'name': 'Al'}}


def titles(text):
    return [title for title, _ in split_story(text)]


class ChapterDetection(unittest.TestCase):
    def test_spelled_out_numbers(self):
        self.assertEqual(titles('Chapter One\nA\n\nChapter Twenty-Two: Ash\nB'), ['Chapter One', 'Chapter Twenty-Two: Ash'])

    def test_roman_numerals(self):
        self.assertEqual(titles('CHAPTER I\nA\n\nCHAPTER XIV - Ash\nB'), ['CHAPTER I', 'CHAPTER XIV - Ash'])

    def test_unseparated_title(self):
        self.assertEqual(titles('Chapter 1 The Lantern\nA\nChapter 2 The Mist\nB'), ['Chapter 1 The Lantern', 'Chapter 2 The Mist'])

    def test_prose_mentioning_a_chapter_is_not_a_heading(self):
        for prose in ('Chapter 3 of the old book was torn.', 'Chapter I was reading ended there.'):
            with self.subTest(prose):
                self.assertEqual(split_story(f'Chapter 1\nHe read.\n{prose}\nEnd.'), [('Chapter 1', f'He read.\n{prose}\nEnd.')])

    def test_prologue_and_epilogue_are_sections(self):
        self.assertEqual(split_story('Prologue\nX\n\nChapter 1\nY\n\nEpilogue: Dawn\nZ'), [('Prologue', 'X'), ('Chapter 1', 'Y'), ('Epilogue: Dawn', 'Z')])

    def test_text_before_first_heading_is_kept(self):
        self.assertEqual(split_story('My Novel\nby Me\n\nChapter 1\nY'), [('Front matter', 'My Novel\nby Me'), ('Chapter 1', 'Y')])

    def test_byte_order_mark_does_not_hide_first_heading(self):
        self.assertEqual(split_story('\ufeffChapter 1\nY'), [('Chapter 1', 'Y')])

    def test_hindi_heading_still_detected(self):
        self.assertEqual(titles('अध्याय 1\nक\n\nअध्याय 2: दीप\nख'), ['अध्याय 1', 'अध्याय 2: दीप'])


class Beats(unittest.TestCase):
    def test_hard_wrapped_sentence_is_one_beat(self):
        self.assertEqual([b['text'] for b in source_beats('Mira walked slowly to\nthe old gate and\nstopped.\nIt was shut.', CAST)],
                         ['Mira walked slowly to the old gate and stopped.', 'It was shut.'])

    def test_wrap_before_a_capital_is_joined_when_line_is_full_width(self):
        first = 'The path wound for miles between the pines until it met'
        self.assertEqual([b['text'] for b in source_beats(first + '\nMoonbridge at last.', CAST)], [first + ' Moonbridge at last.'])

    def test_wrap_never_swallows_speaker_line_or_scene_break(self):
        beats = source_beats('She turned to\nMira: Run!\n* * *\nlater, silence.', CAST)
        self.assertEqual([(b['speaker'], b['text']) for b in beats],
                         [('narrator', 'She turned to'), ('mira', 'Run!'), ('narrator', '* * *'), ('narrator', 'later, silence.')])

    def test_long_layout_is_requested_in_bounded_groups_and_kept_in_order(self):
        import local_engine
        sizes = []
        def worker(url, payload, timeout):
            sizes.append(len(payload['beats']))
            return {'panels': [{'beat': i + 1, 'scene': 'room', 'camera': 'wide'} for i in range(len(payload['beats']))]}
        original = local_engine.request_local_json
        local_engine.request_local_json = worker
        try:
            panels = local_layout([{'speaker': 'narrator', 'text': str(i)} for i in range(95)], 'http://127.0.0.1:9/layout')
        finally:
            local_engine.request_local_json = original
        self.assertEqual(sizes, [40, 40, 15])
        self.assertEqual([p['beat'] for p in panels], list(range(1, 96)))


class SceneAndCast(unittest.TestCase):
    def test_scene_words_match_whole_words(self):
        for text in ('The bedraggled boy sat.', 'He bought a workshop manual.', 'They gardened no more.'):
            with self.subTest(text):
                self.assertEqual(scene_for(text, 'night'), 'night')

    def test_scene_plurals_and_moonlight_match(self):
        self.assertEqual(scene_for('Flowers everywhere.', 'room'), 'garden')
        self.assertEqual(scene_for('Moonlight fell.', 'room'), 'night')
        self.assertEqual(scene_for('पुल पर कोहरा था।', 'room'), 'bridge')


class ProjectRuns(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name) / 'दीप'; self.s = Studio(self.root)

    def tearDown(self):
        self.s.close(); self.tmp.cleanup()

    def cast(self, **names):
        create_identity(self.s, {'characters': {cid: {'name': name, **COLORS} for cid, name in names.items()}}); lock_identity(self.s)

    def test_short_name_inside_another_word_does_not_add_character(self):
        self.cast(mira='Mira', al='Al')
        characters = json.loads((self.root / 'assets' / 'identity.json').read_text(encoding='utf-8'))['characters']
        beat = {'speaker': 'narrator', 'text': "Mira's smile always returned."}
        layers, _ = panel_layer(self.s, 'room', beat, {'beat': 1, 'scene': 'room', 'camera': 'wide'}, characters, 'x', None)
        self.assertEqual([l['character_id'] for l, _ in layers if 'character_id' in l], ['mira'])

    def test_sixty_paragraph_chapter_completes_with_every_line(self):
        lines = [f'Paragraph number {i} ends here.' for i in range(60)]
        self.s.import_story('Chapter One\n' + '\n\n'.join(lines)); self.cast(mira='Mira')
        self.assertEqual(auto_run(self.s, once=True, min_ram_gb=0, allow_battery=True), 'done')
        dialogue = json.loads((self.root / 'chapters' / '0001' / 'dialogue.json').read_text(encoding='utf-8'))
        self.assertEqual([b['text'] for page in dialogue for b in page], lines)

    def test_status_prints_non_latin_project_path_when_piped(self):
        env = {k: v for k, v in os.environ.items() if k not in ('PYTHONUTF8', 'PYTHONIOENCODING')}
        r = subprocess.run([sys.executable, str(ROOT / 'studio.py'), '--project', str(self.root), 'status'], capture_output=True, env=env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.decode('utf-8'))['project'], str(self.root.resolve()))

    def test_image_worker_reads_non_latin_character_name(self):
        self.cast(mira='मीरा')
        locked = json.loads((self.root / 'assets' / 'identity.json').read_text(encoding='utf-8'))
        request = {'schema': 'motion-webtoon-image-v1', 'width': W, 'height': H, 'scene': 'room', 'camera': 'wide', 'beat': 'x', 'identity_digest': sha(canonical(locked)), 'subjects': locked['characters']}
        response = make_response(request, self.root, lambda prompt, seed: Image.new('RGB', (512, 640)))
        self.assertEqual(response['layers'][1]['character_id'], 'mira')


if __name__ == '__main__':
    unittest.main()
