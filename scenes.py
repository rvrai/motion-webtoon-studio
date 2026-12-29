"""Group a chapter's paragraphs into drawn scenes. All text stays, in order, as bubbles under its scene."""
from __future__ import annotations
from mood import WORDS, moods_for

MAX_BUBBLES, MAX_TEXT = 12, 1000


def key_beat(beats, moods):
    """The narration most worth drawing: strongest mood words, then the fullest description."""
    told = [i for i, b in enumerate(beats) if b['speaker'] == 'narrator' and any(c.isalpha() for c in b['text'])]
    if not told: return None
    return max(told, key=lambda i: (len(WORDS[moods[i]].findall(beats[i]['text'])) if moods[i] in WORDS else 0, min(len(beats[i]['text']), 300), -i))


def group_scenes(beats, target):
    moods = moods_for(beats); weight = [len(b['text']) + 40 for b in beats]; spans = []; start = 0
    while start < len(beats):
        goal = sum(weight[start:]) / max(1, target - len(spans)); end = start + 1; size = weight[start]; text = len(beats[start]['text'])
        while end < len(beats) and end - start < MAX_BUBBLES and text + len(beats[end]['text']) <= MAX_TEXT:
            if size + weight[end] / 2 > goal or (moods[end] != moods[end - 1] and size >= .7 * goal): break
            size += weight[end]; text += len(beats[end]['text']); end += 1
        spans.append((start, end)); start = end
    out = []; camera = None
    for a, b in spans:
        part = beats[a:b]; i = key_beat(part, moods[a:b]); at = a + (i or 0); mood = moods[at]; talk = sum(x['speaker'] != 'narrator' for x in part)
        if camera is None or mood in ('action', 'epic'): camera = 'wide'
        elif talk * 2 >= len(part) or mood in ('sad', 'tense', 'warm'): camera = 'close' if camera == 'medium' else 'medium'
        else: camera = 'medium' if camera == 'wide' else 'wide'
        named = next((x for x in part if x['speaker'] not in ('narrator', 'voice')), None)
        key = part[i] if i is not None else named or {'speaker': 'narrator', 'text': 'The conversation continues.'}
        out.append({'beats': part, 'key': key, 'at': at, 'mood': mood, 'camera': camera})
    return out
