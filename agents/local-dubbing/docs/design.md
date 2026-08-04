# Local Dubbing - design notes

## Goal
A hyperlocal, tool-cheap alternative to cloud dubbing services (HeyGen) for
regional languages: transcribe on-device, translate with whatever model the
router finds, synthesize speech locally, and mux — all with stdlib plus a
handful of local CLIs. Good for low-bandwidth or privacy-sensitive users.

## Architecture
```
check(video)     which() scan for ffmpeg / whisper / piper / espeak-ng / gtts
plan(video)      build 4-step pipeline, print it, then translate transcript -> .srt
run(video)       execute the steps whose tools are installed, skip the rest
srt-time(file)   stdlib regex .srt parser -> cue count + overlap report
```

## Design decisions
- **srt parsing is regex + line scanning, not a dependency.** `TIMESTAMP_RE`
  accepts both `,` and `.` milliseconds, handles CRLF (Windows files), and
  tolerates stray non-cue lines. Timings are normalized to integer ms.
- **Overlap check** sorts cues by start/end and flags every case where the
  next cue starts before the previous ends — a real dubbing artifact source.
- **LLM calls are always guarded.** `build_router` + `translate_transcript`
  are wrapped in `try/except`; on failure we write a placeholder `.srt`
  containing an explicit manual-translation marker and print the note to
  stderr. A dubbing pipeline must not die because the model is down.
- **`plan` degrades to a placeholder transcript** if whisper hasn't run yet,
  so the printed pipeline and translation step always work end-to-end.
- **`run` checks every tool before touching it.** Missing whisper is a hard
  error (there is no transcript to translate); missing tts/ffmpeg is a skip
  with a clear message and the partial outputs are left in the out-dir.
- **`tts_command` is tool-parametric** (piper/espeak-ng/gtts) so the best
  installed engine is used and the printed command stays honest.
- Reuses `shared/` router: 5 cloud defaults + androidllm fallback.

## Failure modes
- LLM down: placeholder `.srt` + manual-translation note (never a crash).
- Whisper missing: `run` exits 1 with install hints; `plan` still prints.
- TTS missing: translation still happens, TTS step skipped.
- ffmpeg missing: cue audio stays in out-dir, mux skipped.

## Test coverage
- srt parser: valid count, first-cue timings, multiline text, CRLF, empty/garbage.
- overlap detection: overlapping and non-overlapping samples.
- check: injected `which_fn` incl. the tts fallback chain.
- plan: prints whisper/tts/ffmpeg steps; LLM failure writes the placeholder srt.
- run: missing whisper -> non-zero + clear error.
