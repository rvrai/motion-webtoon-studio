"""Paragraphs are grouped into a chapter's scenes; every word survives, in order."""
import json, tempfile, unittest
from pathlib import Path
from studio import Studio
from local_engine import create_identity, lock_identity, auto_run, source_beats
from scenes import group_scenes

COLORS = {'hair': '#252738', 'skin': '#E9AD87', 'clothing': '#EAA849', 'accessory': '#68CFC7'}
beat = lambda text, speaker='narrator': {'speaker': speaker, 'text': text}


class Grouping(unittest.TestCase):
    def test_every_beat_is_kept_in_order_near_the_target(self):
        for count in (1, 5, 14, 57, 124, 400):
            beats = [beat(f'Line {i} ' + 'word ' * (i % 23)) for i in range(count)]; groups = group_scenes(beats, 14)
            self.assertEqual([b for g in groups for b in g['beats']], beats)
            self.assertTrue(all(1 <= len(g['beats']) <= 12 for g in groups))
            if 14 <= count <= 124: self.assertTrue(11 <= len(groups) <= 18, (count, len(groups)))

    def test_a_scene_never_holds_a_wall_of_text(self):
        for g in group_scenes([beat('x' * 480) for _ in range(20)], 6):
            self.assertLessEqual(sum(len(b['text']) for b in g['beats']), 1000)

    def test_picture_shows_the_strongest_narration_not_the_talk(self):
        g = group_scenes([beat('Stay back!', 'voice'), beat('He waited.'), beat('The monster lunged and clashed with his sword.')], 1)[0]
        self.assertEqual(g['key'], beat('The monster lunged and clashed with his sword.')); self.assertEqual(g['mood'], 'action')

    def test_pure_talk_never_hands_spoken_words_to_the_artist(self):
        g = group_scenes([beat('Stay back!', 'voice'), beat('Why?', 'voice')], 1)[0]
        self.assertEqual(g['key']['speaker'], 'narrator'); self.assertNotIn('Stay back', g['key']['text'])

    def test_cameras_vary(self):
        self.assertGreaterEqual(len({g['camera'] for g in group_scenes([beat(f'Line {i}.') if i % 3 else beat('Hm.', 'voice') for i in range(60)], 14)}), 2)


class Speech(unittest.TestCase):
    def test_paragraph_that_is_only_speech_becomes_an_unnamed_bubble(self):
        self.assertEqual(source_beats('"Anything else? More details?"\n\nThe girl shook her head.', {}), [beat('Anything else? More details?', 'voice'), beat('The girl shook her head.')])

    def test_two_quotes_or_a_quoted_word_stay_as_written(self):
        for text in ('"No," he said, "never."', '"Closed" was on the sign.'): self.assertEqual(source_beats(text, {}), [beat(text)])


class Chapter(unittest.TestCase):
    def test_grouped_chapter_publishes_all_text_with_unnamed_speech(self):
        with tempfile.TemporaryDirectory() as d:
            s = Studio(d)
            try:
                s.import_story('Chapter 1\n' + '\n\n'.join(f'Mira passed lamp {i}.' if i % 3 else f'"Lamp {i}!"' for i in range(45))); s.setmeta('scenes_per_chapter', 14)
                create_identity(s, {'characters': {'mira': {'name': 'Mira', **COLORS}}}); lock_identity(s)
                self.assertEqual(auto_run(s, once=True, min_ram_gb=0, allow_battery=True), 'done', s.status()['blocked'])
                pages = json.loads((Path(d) / 'chapters/0001/dialogue.json').read_text(encoding='utf-8'))
                self.assertTrue(11 <= len(pages) <= 18); lines = [b for p in pages for b in p]
                self.assertEqual([b['text'] for b in lines], [f'Mira passed lamp {i}.' if i % 3 else f'Lamp {i}!' for i in range(45)])
                self.assertEqual({b['speaker'] for b in lines}, {'Narrator', ''})
            finally: s.close()


if __name__ == '__main__':
    unittest.main()
