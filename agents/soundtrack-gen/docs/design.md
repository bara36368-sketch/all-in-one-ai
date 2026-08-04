# AI Soundtrack Gen - design notes

## Goal
Turn a rough scene list (name, start-end seconds, mood) into actionable
music and SFX instructions a video editor can paste into Suno/Udio or run
through sox - with zero model calls and zero dependencies.

## Architecture
```
cue(spec|csv)   parse scenes -> warn on overlaps -> write cue.json
plan(cue.json)  KB lookup per scene -> recommendation card
prompts(cue)    text blocks or Suno/Udio params {prompt,style,bpm,duration,instrumental}
render(cue)     sox synth tone-loop commands when ffmpeg+sox exist
```

## Design decisions
- **The music-theory KB is the source of truth.** `MUSIC_KB` maps each of
  the six required moods to a bpm tuple, scale/mode, instrument palette,
  and loudness target; `build_prompt` interpolates them into a paste-ready
  prompt so prompt text can never drift from the KB. `kb_entry` falls back
  to `DEFAULT_MOOD` (100-120 bpm minor) for unknown moods instead of
  failing.
- **Scene parsing is permissive but validated.** Both the `--scenes` flag
  and the CSV path produce the same dict schema (`name`, `start`, `end`,
  `mood`), so downstream code (`plan`, `prompts`, `render`) only ever sees
  one shape. CSV uses a `csv.DictReader` with header `name,start,end,mood`.
- **Overlap is a warning, not an error.** `find_overlaps` reports any two
  scenes whose ranges intersect; `cue` prints `[warn]` to stderr but still
  writes the file, because editors often want overlapping beds. Adjacent
  ranges (end == next start) are not flagged.
- **Suno params are exactly five keys.** `prompts_suno` emits
  `{prompt, style, bpm, duration, instrumental}` with `instrumental: true`
  and bpm taken as the midpoint of the KB range - the test asserts the
  exact key set so the contract can't silently change.
- **`render` is gated on tool detection.** `detect_tools(checker)` takes an
  injectable callable (tests stub both tool states). With ffmpeg+sox it
  prints `sox -n ... synth sine|sawtooth <freq> ...` beds tuned to the
  scene bpm (freq = bpm/60); otherwise it degrades to the Suno/Udio hint.
- **`cue.json` is the interchange format** - a `{"scenes": [...]}` envelope
  that `plan`, `prompts`, and `render` all load via `load_cue`, which
  rejects an empty scene list.

## Failure modes
- Empty `--scenes` / CSV with no rows: `SystemExit` "no scenes parsed".
- `cue.json` with an empty scene list: `ValueError` from `load_cue`.
- Unknown mood: default card (never crashes the plan).
- No ffmpeg/sox: `render` prints the Suno/Udio fallback line.

## Test coverage
- Flag-string parsing and CSV-with-header parsing; empty-spec errors.
- Overlap detection (true overlap vs adjacent ranges); `[warn]` on stderr.
- KB bpm mapping for all six moods; unknown-mood fallback.
- Plan cards carry bpm + palette + prompt + sfx; plan output renders them.
- Suno params exact key set, `instrumental: true`, midpoint bpm.
- Tone-loop commands contain `sox -n` + `synth`; render fallback text.
- `cue` writes a loadable `cue.json`; `load_cue` rejects empty scenes.
