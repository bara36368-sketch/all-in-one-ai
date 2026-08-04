# Audio Repair - design notes

## Goal
A reproducible repair chain for voice/music takes: the same stages in the
same order, every one shown as an exact command with a plain-language
explanation, so a user can either copy the chain or run it directly.

## Architecture
```
detect_tools()            ffmpeg / sox / rnnoise / demucs on PATH
build_plan()              fixed-order stage list (highpass -> de-ess -> noise -> demucs?)
repair_audio()            execute the chain, or print it with --dry-run
profile_commands()        sox noiseprof + ffmpeg noise-sample snippets
resolve_duration()        explicit --duration > ffprobe total > 5s default
```

## Design decisions
- **Stage order is fixed and asserted.** `highpass` always precedes the
  noise stage; `demucs`, when present, is always last. Tests pin the order
  so a refactor can't silently re-arrange the chain.
- **Noise reference has two entry points.** `--noise-profile` injects an
  rnnn model directly (no sampling stage, the `arnndn` filter names it).
  Otherwise a `--duration` (default 5s, capped by the file's probed length)
  yields a `noise-sample` stage that extracts the reference clip first. When
  neither is given and ffprobe is missing, the 5s default kicks in - no
  crash, no network.
- **Mode gates only the demucs stage.** `voice` appends vocal isolation;
  `music` and `auto` don't. The audio pipeline itself is identical.
- **`repair` is dry-run safe.** `--dry-run` builds the plan and prints it
  without calling the exec runner, so dry-run and live paths share one plan.
- **Tool presence is checked up front.** A missing ffmpeg exits nonzero with
  a clear message before any command is attempted; intermediate files go
  into a `<stem>_repair/` folder created on demand.
- **Injection seams for offline testing.** `which`, `run_probe`, `exec_command`
  are module-level; tests patch them with a fake which map, a fake probe
  (returns None / a duration) and a recording runner.

## Failure modes
- ffmpeg missing: `repair`/`check` exit nonzero with a named-missing-tool message.
- Stage fails mid-chain: stop immediately, report the failed stage name.
- ffprobe missing: duration falls back to 5s, so noise sampling still works.
- Demucs missing in `--mode voice`: the plan still lists it (advisory) but
  `repair` will fail on that stage - surfaced by the stage error path.

## Test coverage
- `check` dict with injected `which`.
- Stage order: `highpass` before the noise stage; `demucs` last when present.
- `voice` includes `demucs`, `music`/`auto` do not.
- Noise profile path: no sampling stage, profile name in the command.
- Expected flags: `highpass=f=80`, `acompressor`, `arnndn`,
  `--two-stems=vocals`, `-t <duration>`.
- `--dry-run` records zero exec calls.
- Missing ffmpeg -> nonzero + stderr message.
- Full chain executes one call per stage.
- `profile_commands` contains `trim <start> <len>`, `noiseprof`,
  `-ss`/`-t` and the sample names.
- Duration: explicit value wins; probe caps at file length; no ffprobe -> 5s.
