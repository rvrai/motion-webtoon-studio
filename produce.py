"""Turn queued chapters into storyboards with the local text model, one saved chapter at a time."""
from __future__ import annotations
import json
from local_engine import source_beats
from planner import PlanError, new_bible, plan_chapter
from scenes import group_scenes
from studio import atomic, canonical


def load_bible(s):
    path = s.root / 'bible.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else new_bible()


def plan_chapters(s, chapters, model, report=lambda *a: None):
    planned, held = [], {}; target = int(s.meta('scenes_per_chapter') or 14)
    for chapter in chapters:
        path = s.root / 'storyboards' / f'{chapter:04}.json'
        if path.exists(): continue
        body = s.db.execute('SELECT body FROM chapters WHERE id=?', (chapter,)).fetchone()['body']
        split = lambda cast: group_scenes(source_beats(body, cast), target)
        try: board, bible, added = plan_chapter(split, load_bible(s), model)
        except PlanError as e: held[chapter] = str(e); report(chapter, 'held', str(e)); continue
        # Bible first: a stop between the two files only means this chapter is planned again.
        atomic(s.root / 'bible.json', canonical(bible)); atomic(path, canonical({**board, 'cast': sorted(bible['characters'])}))
        planned.append(chapter); report(chapter, 'planned', added)
    return {'planned': planned, 'held': held}
