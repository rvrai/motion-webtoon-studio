"""Planning many chapters in a row: saved after each one, never redone, and stable as the cast grows."""
import json, tempfile, unittest
from pathlib import Path
from studio import Studio, atomic, canonical
from local_engine import source_beats, storyboard_beats
from produce import load_bible, plan_chapters

PERSON = {'appearance': 'grey coat', 'hair': '#111111', 'skin': '#aa8877', 'clothing': '#cc8833', 'accessory': '#225544'}
STORY = 'Chapter 1\nMira waited.\n\n"Run!" Mira shouted.\n\n"Stop," Tavi called.\n\nThe wall fell.\n\nChapter 2\nTavi came in.\n\n"Late again," Tavi said.\n\nMira laughed.'


class Model:
    """Finds the named people, then plans as many scenes as the schema demands."""
    def __init__(self, *people): self.people = list(people); self.calls = 0
    def __call__(self, prompt, schema):
        self.calls += 1; fields = schema['properties']
        if 'locations' in fields: return json.dumps({'characters': [{'name': n, **PERSON} for n in self.people.pop(0)], 'locations': [{'name': 'Hall', 'description': 'stone hall'}]})
        if 'lines' in fields: return json.dumps({'lines': [{'line': n + 1, 'speaker': 'other'} for n in range(fields['lines']['minItems'])]})
        if 'evidence' in fields: return json.dumps({'evidence': '', 'changed': False, 'label': 'none', 'appearance': 'none', 'clothing': '#777777'})
        return json.dumps({'location': 'hall', 'characters': [], 'camera': 'wide', 'mood': 'calm', 'direction': 'Dust falls.'})


class Produce(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.s = Studio(self.tmp.name); self.s.import_story(STORY); self.s.setmeta('scenes_per_chapter', 4)

    def tearDown(self): self.s.close(); self.tmp.cleanup()

    def test_plans_are_saved_per_chapter_and_not_repeated(self):
        model = Model(['Mira'], ['Tavi']); self.assertEqual(plan_chapters(self.s, [1, 2], model), {'planned': [1, 2], 'held': {}})
        self.assertEqual(sorted(load_bible(self.s)['characters']), ['mira', 'tavi']); calls = model.calls
        self.assertEqual(plan_chapters(self.s, [1, 2], model), {'planned': [], 'held': {}}); self.assertEqual(model.calls, calls)

    def test_earlier_plan_still_fits_after_new_people_arrive(self):
        plan_chapters(self.s, [1, 2], Model(['Mira'], ['Tavi'])); cast = load_bible(self.s)['characters']
        body = self.s.db.execute('SELECT body FROM chapters WHERE id=1').fetchone()['body']
        self.assertEqual(json.loads((self.s.root / 'storyboards/0001.json').read_text(encoding='utf-8'))['cast'], ['mira'])
        self.assertNotEqual(source_beats(body, cast), source_beats(body, {'mira': cast['mira']})) # knowing Tavi does change the split
        self.assertEqual(storyboard_beats(self.s, 1, body, cast), source_beats(body, {'mira': cast['mira']}))

    def test_a_chapter_that_cannot_be_planned_is_reported_and_others_continue(self):
        class Broken(Model):
            def __call__(self, prompt, schema):
                if 'Late again' in prompt: return 'nonsense'
                return super().__call__(prompt, schema)
        out = plan_chapters(self.s, [2, 1], Broken(['Mira'])); self.assertEqual(out['planned'], [1]); self.assertIn('valid plan', out['held'][2])
        self.assertFalse((self.s.root / 'storyboards/0002.json').exists())

    def test_storyboard_cast_must_be_known(self):
        atomic(self.s.root / 'storyboards/0001.json', canonical({'cast': ['ghost'], 'scenes': []}))
        with self.assertRaisesRegex(ValueError, 'Storyboard'): storyboard_beats(self.s, 1, 'x', {})


if __name__ == '__main__':
    unittest.main()
