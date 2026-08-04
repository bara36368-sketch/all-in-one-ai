# Video Upscaler - design notes

## Goal
Turn "I want this video in 4k" into exact, copy-pasteable commands without
guessing: probe the real source resolution, pick the target, print the
pipeline with tools that actually exist on this machine, and (optionally)
run it.

## Architecture
```
check()           detect ffmpeg/ffprobe + first upscaler binary on PATH
build_plan()      probe source -> compute scale factors -> emit stages
run_video()       build_plan + execute each stage, stop on first failure
list_videos()     batch driver: *.mp4/*.mov/*.mkv/*.webm/*.avi in a dir
```

## Design decisions
- **Resolution probing is soft.** `_probe_ffprobe` shells out to ffprobe and
  returns `None` on any failure; `build_plan` then falls back to
  `--width/--height`, and finally to an unknown `0x0` source rather than
  crashing. `plan` must work even on machines without ffprobe.
- **Scale factors are computed, not assumed.** `sx = target_w / source_w`,
  `sy = target_h / source_h` printed with two decimals (e.g. 480p -> 4k
  prints `4.50 x 4.50`). The final encode always scales to the exact target
  size via `scale=...:flags=lanczos`.
- **Two upscale paths.** With a realesrgan/waifu2x binary: 3 stages
  (extract -> upscale -> encode). Without one (or with `--no-upscaler`):
  a single ffmpeg `lanczos,unsharp` encode stage. The plan never references
  a tool that isn't on PATH.
- **Injection seams for offline testing.** `which`, `run_probe`,
  `exec_command` are module-level so tests patch them: fake probe output,
  recording exec runners, and a fake which map all avoid real binaries.
- **`run` fails fast.** Missing file -> error; missing ffmpeg -> error;
  unknown source resolution -> error; any nonzero stage -> stop with the
  failing stage name. Frame directories are created before extraction.
- **Paths go through `shlex.quote`** so pipelines with spaces are safe to
  paste. Stdlib only; `sys.path` insert keeps the layout consistent with the
  other agents even though no `shared/` helper is needed here.

## Failure modes
- ffprobe missing/erroring: falls back to `--width/--height`, else unknown
  source (scale 0.00) which `run` rejects.
- No upscaler binary: transparent fallback to lanczos+sharpen; `plan` says so.
- Stage failure mid-run: nonzero exit, failed stage named on stderr.

## Test coverage
- `check` found/missing via injected `which`.
- `plan` with an injected fake ffprobe result (854x480 -> 3840x2160).
- Fallback to `--width/--height` when ffprobe is absent.
- Scale-factor math for 480p -> 4k.
- Expected flags: `-vsync 0`, `-s 4`, `libx265`, `-crf 26/18`,
  `-preset veryfast/slow`, `scale=...lanczos`, `unsharp`.
- `--no-upscaler` collapses to a single encode stage.
- `shlex.quote` of paths with spaces.
- `run` missing-tool and unknown-source paths return nonzero with a message.
- `run` executes all stages via an injected recorder.
- `batch` lists only video extensions, one level deep.
