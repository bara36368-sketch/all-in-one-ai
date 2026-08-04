# Video Upscaler

Detects upscaling tools on PATH and turns a video into a concrete command
pipeline: ffmpeg frame extraction -> realesrgan/waifu2x upscale ->
ffmpeg libx265 re-encode. No upscaler installed? It prints an ffmpeg-only
lanczos + sharpen fallback. Stdlib only.

## Quick start

```
python video_upscaler.py check                          # what tools are available
python video_upscaler.py plan clip.mp4 --target 4k      # probe + print pipeline
python video_upscaler.py plan clip.mp4 --target 4k --mode quality
python video_upscaler.py plan clip.mp4 --no-upscaler    # ffmpeg-only fallback
python video_upscaler.py run clip.mp4                   # actually run it
python video_upscaler.py batch D:\videos --target 8k    # plan a whole folder
```

`plan`/`run`/`batch` fall back to `--width W --height H` for the *source*
resolution when `ffprobe` is missing or returns nothing. Targets are
`2k` (2560x1440), `4k` (3840x2160), `8k` (7680x4320). Modes: `fast`
(crf 26, `veryfast`) and `quality` (crf 18, `slow`).

## Tool detection

- `ffmpeg` and `ffprobe` are looked up with `shutil.which`.
- The upscaler is the first of `realesrgan-ncnn-vulkan`, `realesrgan`,
  `waifu2x-ncnn-vulkan`, `waifu2x`, `waifu2x-caffe` found on PATH.
- `check` prints found/missing and exits nonzero when a core tool is absent.

## Pipeline shape

1. `ffmpeg -vsync 0` extracts `frame_%06d.png`
2. upscaler binary upscales the frames 4x
3. `ffmpeg -vf scale=...:flags=lanczos,unsharp=5:5:1.0 -c:v libx265` re-encodes

`--no-upscaler` (or no binary present) collapses to a single ffmpeg encode
step. All paths are `shlex.quote`d so the printed commands can be copied
into a shell.

## Tests

```
python -m unittest discover -s tests -v
```

Network-free: `which`, `run_probe` and the exec runner are injected or
mocked; no real tools run.
