"""Speech sits inside the picture, points at its speaker, never covers a face, and never loses a word."""
import unittest
from unittest.mock import patch
import numpy as np
from PIL import Image, ImageDraw
import bubbles, library
from bubbles import find_faces, heads, kind, panels, split_text, touching
from local_engine import source_beats

SUNNY = {'hair': '#15151A', 'skin': '#F0DDD2'}; COP = {'hair': '#9A9A9C', 'skin': '#D9A98A'}
W, H = 720, 900


def scene(*people, back='#24507c', skin='#e8b898'):
    """Flat drawing: hair over a face over a dark body, at (x, y, size, hair colour)."""
    im = Image.new('RGB', (W, H), back); d = ImageDraw.Draw(im)
    for x, y, s, hair in people: d.rectangle((x - s, y + s * .6, x + s, y + s * 5), fill='#303038'); d.ellipse((x - s * .75, y - s * 1.1, x + s * .75, y + s * .5), fill=hair); d.ellipse((x - s * .5, y - s * .5, x + s * .5, y + s * .65), fill=skin)
    return im


def talk(*lines): return [{'speaker': 'Narrator' if by is None else by.title(), 'by': by, 'text': t} for by, t in lines]


class Bubbles(unittest.TestCase):
    def setUp(self): face = library.font(bubbles.FACE); self.measure = lambda i: library.shapes(i['text'], face, i.get('label'))
    def lay(self, dialogue, faces, lead=None): return panels(dialogue, faces, W, H, self.measure, lead)

    def test_each_person_is_found_by_their_own_colours(self):
        f = find_faces(scene((180, 250, 80, '#a0a0a2'), (540, 420, 80, '#101014')), {'sunny': SUNNY, 'cop': COP})
        self.assertAlmostEqual(f['sunny'][0] * W, 540, delta=45); self.assertAlmostEqual(f['cop'][0] * W, 180, delta=45)

    def test_pale_tinted_wall_is_not_mistaken_for_grey_hair(self):
        im = scene((180, 250, 80, '#a0a0a2'), (540, 420, 80, '#101014'), back='#6a90a8'); f = find_faces(im, {'cop': COP, 'sunny': SUNNY})
        self.assertAlmostEqual(f['cop'][0] * W, 180, delta=45); self.assertAlmostEqual(f['sunny'][0] * W, 540, delta=45)

    def test_pale_face_is_not_mistaken_for_somebody_elses_grey_hair(self):
        f = find_faces(scene((180, 250, 80, '#7196ad'), (540, 420, 80, '#050406'), back='#164878', skin='#c0b2b0'), {'cop': COP, 'sunny': SUNNY}) # colours measured in a real blue-lit scene
        self.assertAlmostEqual(f['cop'][0] * W, 180, delta=45); self.assertAlmostEqual(f['sunny'][0] * W, 540, delta=45)

    def test_two_small_guesses_on_one_big_face_are_one_person(self):
        im = scene((220, 300, 150, '#a0a0a2'), (600, 560, 45, '#101014')); w, h = bubbles.SMALL
        def guess(*peaks):
            s = np.zeros((h, w))
            for x, y, v in peaks: s[y, x] = v
            return [(s, 8)]
        brow, cheek, own = (38, 56), (50, 64), (120, 112) # sunny scores higher on the policeman's cheek than on his own face
        with patch.object(bubbles, 'face_scores', lambda image, person: guess((*brow, .6)) if person is COP else guess((*cheek, .5), (*own, .4))): f = find_faces(im, {'cop': COP, 'sunny': SUNNY})
        self.assertLess(f['cop'][0], .5); self.assertAlmostEqual(f['sunny'][0] * W, 600, delta=60)

    def test_a_tail_never_runs_through_another_bubble(self):
        face = library.font(bubbles.FACE); faces = {'cop': (.5, .15, .12)}; first = (200, 400, 520, 560, ['Words']); second = (200, 572, 520, 700, ['More'])
        items = [{'kind': 'speech', 'text': 'Words', 'by': 'sunny'}, {'kind': 'speech', 'text': 'More', 'by': 'cop'}]
        alone = bubbles.draw_bubbles(items[:1], [first], faces, W, H, face).crop(first[:4]); both = bubbles.draw_bubbles(items, [first, second], faces, W, H, face).crop(first[:4])
        self.assertEqual(alone.tobytes(), both.tobytes())

    def test_nobody_is_invented_in_an_empty_place(self): self.assertEqual(find_faces(scene(), {'sunny': SUNNY}), {})

    def test_bubbles_avoid_faces_and_each_other_and_read_downwards(self):
        faces = {'sunny': (.75, .4, .1), 'cop': (.25, .25, .1)}; dialogue = talk(('cop', 'Where does this old road lead to?'), ('sunny', 'Nobody here has ever told me that.'), ('cop', 'Listen carefully.'), (None, 'He nodded.'), ('sunny', 'A long answer that keeps going. ' * 12))
        for p in self.lay(dialogue, faces):
            for i, b in enumerate(p['boxes']):
                self.assertTrue(0 <= b[0] and b[2] <= W and 0 <= b[1] and b[3] <= p['height'])
                for head in heads(p['faces'], W, p['height']).values(): self.assertFalse(touching(b, head))
                for other in p['boxes'][:i]: self.assertFalse(touching(b, other)); self.assertGreater(b[1], other[1])

    def test_every_word_survives_in_order(self):
        text = 'If you get a combat Aspect, things will be easier… Well, almost. ' * 7 + 'word' * 60; self.assertEqual(''.join(' '.join(split_text(text)).split()), ''.join(text.split()))
        dialogue = talk(('cop', text.strip()), (None, 'It was dark.'), ('sunny', 'Oh.')); parts = self.lay(dialogue, {'cop': (.5, .3, .12)})
        self.assertEqual(''.join(''.join(i['text'].split()) for p in parts for i in p['items']), ''.join((text + 'Oh.').split())); self.assertEqual([c['text'] for p in parts for c in p['captions']], ['It was dark.'])

    def test_big_close_up_still_keeps_the_face_clear(self):
        for p in self.lay(talk(('cop', 'The situation you are in and the tools you have should be within your abilities, at least. ' * 4)), {'sunny': (.5, .35, .24)}):
            self.assertIn('sunny', p['faces']); self.assertFalse(any(touching(b, heads(p['faces'], W, p['height'])['sunny']) for b in p['boxes']))

    def test_kinds_of_text(self):
        k = lambda t, who='Narrator': kind({'speaker': who, 'text': t}); self.assertEqual([k("'What?'"), k('[Aspirant! Welcome.]'), k('He ran.'), k("'Tis late, he thought."), k('Hi', 'Sunny'), k('Hi', '')], ['thought', 'system', 'caption', 'caption', 'speech', 'speech'])

    def test_speaker_outside_the_picture_is_named(self):
        item = lambda by: self.lay(talk((by, 'Hello there.')), {'sunny': (.5, .5, .1)})[0]['items'][0]; self.assertEqual(item('cop').get('label'), 'Cop'); self.assertNotIn('label', item('sunny'))

    def test_quotes_inside_a_quote_are_still_speech(self):
        said = lambda t: [(b['speaker'], b['text']) for b in source_beats(t, {})]
        self.assertEqual(said('"He said "keep walking" to me… so I did."'), [('voice', 'He said "keep walking" to me… so I did.')])
        self.assertEqual(said('"Hi," he said. "Bye."'), [('narrator', '"Hi," he said. "Bye."')])


if __name__ == '__main__':
    unittest.main()
