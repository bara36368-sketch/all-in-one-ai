# Local Dubbing

Hyperlocal-language lip-sync dubbing pipeline — a lightweight HeyGen
alternative that runs entirely on your machine. Whisper transcribes, an LLM
rewrites the transcript into an `.srt` in the target language, a TTS engine
(piper / espeak-ng / gtts) renders each subtitle line, and ffmpeg muxes the
dubbed audio back into the video. Nothing leaves the box.

Pipeline: **check -> plan -> run -> srt-time**

## Quick start

```
python local_dubbing.py check                                   # detect local tools
python local_dubbing.py plan clip.mp4 --target-lang id          # print pipeline + srt
python local_dubbing.py run clip.mp4 --target-lang ms --voice ms-my  # do the dub
python local_dubbing.py srt-time subs.srt                       # count + overlap check
```

`plan` writes the translated `.srt` next to the video (or in `--out-dir`) and,
if the LLM is unreachable, degrades to a placeholder `.srt` with a manual
translation note. `run` executes the steps whose tools are present and skips
the rest with a clear message.

## Tooling

| Tool | Used for |
|---|---|
| `whisper` | transcribe video to a subtitle/transcript file |
| piper / espeak-ng / gtts | per-line text-to-speech (any one is enough) |
| `ffmpeg` | replace audio + mux the dub into the final video |

Install hints: `python -m pip install openai-whisper`, `python -m pip install
piper-tts` (or your distro's `espeak-ng`/`gtts-cli`), and ffmpeg from
winget/choco.

## Model

Cloud key in `.env` or local androidllm at `127.0.0.1:8080` — same router as
the other agents (`shared/`).

## Tests

```
python -m unittest discover -s tests -v
```
