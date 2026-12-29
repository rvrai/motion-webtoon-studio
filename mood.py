"""Story mood per beat, and the look that goes with it. Word rules, no model: predictable and instant."""
from __future__ import annotations
import re

WORDS = {
    'action': 'attack attacked battle blade blood charged clash clashed collided dodged explosion exploded fight fought fist kicked killed lunged punch punched slash slashed smashed stabbed strike struck sword swords swung',
    'tense': 'afraid creak creaked creeping crept danger dark darkness dread fear footsteps froze horror nightmare scream screamed shadow shadows shivered silence stalked terrified terror trembled watching whispers',
    'sad': 'alone buried cried crying died farewell funeral goodbye grave grief lonely loss mourned sobbed sorrow tears weeping wept',
    'warm': 'embrace embraced giggled grinned happily happy hug hugged joy kissed laughed laughter love loved smile smiled smiling teased',
    'epic': 'ancient awakened blazed divine dragon gate god gods king legend magic mana power prophecy rune runes summoned throne titan',
}
WORDS = {mood: re.compile(r'(?<!\w)(?:' + '|'.join(words.split()) + r')(?!\w)', re.I) for mood, words in WORDS.items()}
LOOKS = {
    'calm': 'Balanced natural colors, clean inked outlines, soft light, relaxed composition.',
    'action': 'Explosive diagonal composition, bold rough inked outlines, motion blur and flying debris, hard rim light, high contrast with one vivid accent color.',
    'tense': 'Cold desaturated colors, heavy black shadows, sharp thin outlines, tilted camera, unsettling empty space around the figures.',
    'sad': 'Muted blue-grey colors, soft delicate outlines, diffused light, small figures with much quiet empty space.',
    'warm': 'Warm golden and rosy colors, soft rounded outlines, gentle glow, close friendly composition.',
    'epic': 'Monumental low camera angle, vast scale, glowing energy and drifting particles, deep rich colors, dramatic volumetric light.',
}
MOODS = tuple(LOOKS)
LINGER = 2


def moods_for(beats):
    out = []; current, quiet = 'calm', 0
    for beat in beats:
        scores = {mood: len(rule.findall(beat['text'])) for mood, rule in WORDS.items()}; best = max(scores, key=scores.get)
        if scores[best]: current, quiet = best, 0
        elif (quiet := quiet + 1) > LINGER: current = 'calm'
        out.append(current)
    return out


def style_for(mood):
    if mood not in LOOKS: raise ValueError('Unknown mood')
    return LOOKS[mood]
