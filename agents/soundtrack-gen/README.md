# AI Soundtrack Gen

Per-scene music + SFX prompts with mood/tempo control for video editors.
Offline and stdlib-only: a built-in music-theory KB maps each mood to bpm,
scale, instrument palette, loudness target, and a generation prompt. No LLM
call needed.

Pipeline: **cue -> plan -> prompts -> render**

## Quick start

```
python soundtrack_gen.py cue --scenes "intro:0-10:epic,menu:10-30:calm"
python soundtrack_gen.py cue scenes.csv --out-dir ./out
python soundtrack_gen.py plan  ./out/cue.json
python soundtrack_gen.py prompts ./out/cue.json
python soundtrack_gen.py prompts ./out/cue.json --format suno-params
python soundtrack_gen.py render --cue ./out/cue.json
```

## What it does

- **cue** — parses a scene list from the `--scenes` flag
  (`name:start-end:mood`) or a CSV with header `name,start,end,mood`,
  warns about overlapping time ranges, and writes `cue.json`.
- **plan** — prints one recommendation card per scene from the KB:
  bpm range, scale/mode, instrument palette, loudness target, a generation
  prompt, and an SFX prompt.
- **prompts** — dumps ready-to-paste text prompts, or Suno/Udio parameters
  with the exact keys `{prompt, style, bpm, duration, instrumental}`.
- **render** — when `ffmpeg` and `sox` are detected, prints procedural
  tone-loop commands (`sox synth` sine/saw bed at the scene bpm);
  otherwise prints `use Suno/Udio with the prompts above`.

## Mood KB

| mood    | bpm     | scale          | palette                        | loudness |
|---------|---------|----------------|--------------------------------|----------|
| epic    | 120-140 | minor          | brass, drums                   | -8 LUFS  |
| calm    | 60-80   | major/ambient  | pads, soft piano               | -18 LUFS |
| tension | 90-110  | minor/dissonant| drones, pulsing bass           | -14 LUFS |
| happy   | 110-130 | major          | guitar, ukulele                | -10 LUFS |
| sad     | 70-90   | minor          | piano, strings                 | -16 LUFS |
| action  | 140-170 | minor          | electronic, percussion         | -6 LUFS  |

Unknown moods fall back to a generic 100-120 bpm minor recommendation.

## Tests

```
python -m unittest discover -s tests -v
```
