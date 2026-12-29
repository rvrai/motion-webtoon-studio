"""Quoted speech in prose goes to a speaker only when the text names one next to the quote."""
import unittest
from local_engine import source_beats

CAST = {'mira': {'name': 'Mira'}, 'tavi': {'name': 'Tavi'}}


def beats(text):
    return [(b['speaker'], b['text']) for b in source_beats(text, CAST)]


class ProseDialogue(unittest.TestCase):
    def test_tag_after_quote(self):
        self.assertEqual(beats('"Run!" Mira shouted. "Now!"'), [('mira', 'Run!'), ('narrator', 'Mira shouted.'), ('mira', 'Now!')])

    def test_inverted_tag_and_curly_quotes(self):
        self.assertEqual(beats('“Where?” whispered Tavi.'), [('tavi', 'Where?'), ('narrator', 'whispered Tavi.')])

    def test_tag_before_quote(self):
        self.assertEqual(beats('Mira turned and Tavi said quietly, "Wait."'), [('narrator', 'Mira turned and Tavi said quietly,'), ('tavi', 'Wait.')])

    def test_ambiguous_or_untagged_speech_stays_verbatim_narration(self):
        for text in ('"Run!" she shouted.', 'The sign read "Closed" and Mira left.', 'Mira said nothing. "Run!"',
                     '"Run!" Mira shouted. "No!" Tavi replied.', '"Run! Mira shouted.'):
            with self.subTest(text):
                self.assertEqual(beats(text), [('narrator', text)])


if __name__ == '__main__':
    unittest.main()
