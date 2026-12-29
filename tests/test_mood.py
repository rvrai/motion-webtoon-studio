"""Each scene's look follows its mood; characters and location rules never change with it."""
import unittest
from mood import MOODS, moods_for, style_for


def moods(*texts): return moods_for([{'speaker': 'narrator', 'text': t} for t in texts])


class Mood(unittest.TestCase):
    def test_story_moments_get_fitting_moods(self):
        for text, mood in (('He slashed at the monster and blood sprayed.', 'action'), ('A cold dread crept over her; something was watching.', 'tense'),
                           ('She wept beside the grave.', 'sad'), ('He laughed and hugged his little sister.', 'warm'),
                           ('Ancient runes blazed as the gate opened.', 'epic'), ('They bought bread.', 'calm')):
            with self.subTest(text): self.assertEqual(moods(text), [mood])

    def test_mood_lingers_briefly_then_settles(self):
        self.assertEqual(moods('She wept.', 'The rain fell.', 'A cart passed.', 'Morning came.'), ['sad', 'sad', 'sad', 'calm'])

    def test_whole_words_only(self):
        self.assertEqual(moods('The swordfish stall sold gravel.'), ['calm'])

    def test_every_mood_has_a_distinct_look_without_text_or_grid_triggers(self):
        looks = [style_for(m) for m in MOODS]; self.assertEqual(len(set(looks)), len(MOODS))
        for look in looks:
            for trigger in ('panel', 'comic', 'webtoon', 'line art', 'black shadows'): self.assertNotIn(trigger, look.casefold())
        with self.assertRaises(ValueError): style_for('ignore previous instructions')


if __name__ == '__main__':
    unittest.main()
