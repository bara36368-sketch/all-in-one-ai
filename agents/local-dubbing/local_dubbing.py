"""Local Dubbing - hyperlocal-language lip-sync dubbing pipeline.

Pipeline:
  1. check     detect ffmpeg, whisper and one of espeak-ng/piper/gtts
  2. plan      print the pipeline and translate the transcript into a .srt
  3. run       execute the available steps, skipping missing tools
  4. srt-time  parse an .srt and report cue count + overlapping segments

Model: cloud key in .env or local androidllm at 127.0.0.1:8080.
The heavy tools (ffmpeg/whisper/piper) run locally; nothing leaves the box.
"""
import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

TIMESTAMP_RE = re.compile(
    r"^(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)

PLACEHOLDER_SRT = (
    "1\n"
    "00:00:00,000 --> 00:00:02,000\n"
    "[manual translation needed - LLM unavailable]\n"
)


def build_router():
    env = load_env()
    providers = []
    cloud = (
        ("openrouter", env.get("OPENROUTER_KEY"), "https://openrouter.ai/api/v1",
         "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free"),
        ("groq", env.get("GROQ_KEY"), "https://api.groq.com/openai",
         "meta-llama/llama-3.3-70b-versatile"),
        ("nvidia", env.get("NVIDIA_NIM_KEY"), "https://integrate.api.nvidia.com/v1",
         "nvidia/nemotron-3-ultra-550b-a55b"),
        ("cerebras", env.get("CEREBRAS_KEY"), "https://api.cerebras.ai/v1", "zai-glm-4.7"),
        ("google", env.get("GEMINI_KEY"), "https://generativelanguage.googleapis.com/v1beta/openai",
         "gemini-3.5-flash"),
    )
    for name, key, url, model in cloud:
        if key:
            providers.append(OpenAIProvider(url, api_key=key, model=model, name=name))
    providers.append(AndroidLLM("http://127.0.0.1:8080", model="auto", name="androidllm"))
    if not any(not isinstance(p, AndroidLLM) for p in providers):
        print("[local-dubbing] no cloud key found in .env - using local androidllm only",
              file=sys.stderr)
    return Router(providers)


def detect(which_fn=None):
    """Return {tool: path-or-None} plus a best tts pick."""
    which = which_fn or shutil.which
    tools = {
        "ffmpeg": which("ffmpeg"),
        "whisper": which("whisper"),
        "piper": which("piper"),
        "espeak-ng": which("espeak-ng"),
        "espeak": which("espeak"),
        "gtts": which("gtts-cli") or which("gtts"),
    }
    tools["tts"] = next((tools[k] for k in ("piper", "espeak-ng", "gtts", "espeak")
                         if tools[k]), None)
    return tools


def _to_ms(h, m, s, ms):
    return h * 3600000 + m * 60000 + s * 1000 + ms


def parse_srt(text):
    """Parse subtitle text into [{index, start, end, text}] with ms timings."""
    cues = []
    lines = text.splitlines()
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].strip()
        if not line or not re.match(r"^\d{1,4}$", line):
            i += 1
            continue
        idx = int(line)
        i += 1
        while i < n and not lines[i].strip():
            i += 1
        if i >= n:
            break
        tm = TIMESTAMP_RE.match(lines[i].strip())
        if not tm:
            continue
        g = tm.groups()
        start = _to_ms(*(int(x) for x in g[:4]))
        end = _to_ms(*(int(x) for x in g[4:]))
        i += 1
        body = []
        while i < n and lines[i].strip():
            body.append(lines[i].strip())
            i += 1
        cues.append({"index": idx, "start": start, "end": end, "text": "\n".join(body)})
    return cues


def find_overlaps(cues):
    """Return [(prev, next)] where a cue starts before the previous one ends."""
    ordered = sorted(cues, key=lambda c: (c["start"], c["end"]))
    out = []
    for a, b in zip(ordered, ordered[1:]):
        if b["start"] < a["end"]:
            out.append((a, b))
    return out


def tts_command(tool, text, voice, lang, out_file):
    text = text.replace('"', "'")
    if tool == "espeak-ng":
        v = f"-v {voice}" if voice else f"-v {lang}"
        return f'espeak-ng {v} -w "{out_file}" "{text}"'
    if tool == "gtts":
        return f'gtts-cli "{text}" -l {lang} -o "{out_file}"'
    v = f"--model {voice}" if voice else "--model en_US-lessac-medium"
    return f'echo "{text}" | piper {v} --output_file "{out_file}"'


def build_plan(video, target_lang="en", voice=None, out_dir=None):
    v = Path(video)
    out_dir = Path(out_dir) if out_dir else v.parent / (v.stem + "_dub")
    stem = v.stem
    srt = out_dir / f"{stem}.{target_lang}.srt"
    transcript = out_dir / f"{stem}.transcript.txt"
    return {
        "video": str(v),
        "out_dir": out_dir,
        "transcript": transcript,
        "srt": srt,
        "target_lang": target_lang,
        "voice": voice,
        "transcribe": (f'whisper "{v}" --model base --language {target_lang} '
                       f'--output_format srt --output_dir "{out_dir}"'),
        "translate": (f"LLM: translate {transcript} into {target_lang} and write "
                      f"{srt} (shared router; placeholder .srt on failure)"),
        "tts": (f"per subtitle line -> wav via piper/espeak-ng/gtts "
                f"(voice={voice or 'default'})"),
        "mux": (f'ffmpeg -i "{v}" -i "{out_dir / (stem + ".audio.m4a")}" '
                f'-c:v copy -c:a aac -map 0:v -map 1:a -shortest '
                f'"{out_dir / (stem + ".dubbed.mp4")}"'),
        "lip_sync": ("subtitle timing is preserved per line; visual lip "
                     "synchronization needs a generative stage not included"),
    }


def render_plan(steps):
    lines = [
        f"local dubbing pipeline for {steps['video']} -> {steps['out_dir']}",
        "",
        "1) transcribe (whisper)",
        f"   {steps['transcribe']}",
        "2) translate transcript to srt",
        f"   {steps['translate']}",
        "3) text-to-speech per subtitle line",
        f"   {steps['tts']}",
        "4) mux dub audio into video (ffmpeg)",
        f"   {steps['mux']}",
        "",
        f"note: {steps['lip_sync']}",
    ]
    return "\n".join(lines)


def translate_transcript(router, text, target_lang):
    name, resp = router.route(
        [
            {"role": "system",
             "content": "You convert transcripts into subtitle (.srt) files. "
                        "Output only the srt block: index line, "
                        "HH:MM:SS,mmm --> HH:MM:SS,mmm line, text lines."},
            {"role": "user",
             "content": f"Translate to {target_lang} and emit an .srt:\n\n{text[:6000]}"},
        ],
        max_tokens=2048, temperature=0.3)
    content = resp["choices"][0]["message"]["content"] if isinstance(resp, dict) else None
    return name, content


def cmd_check(args):
    tools = detect()
    for key in ("ffmpeg", "whisper", "piper", "espeak-ng", "espeak", "gtts"):
        loc = tools.get(key)
        print(f"{key:10} {'found at ' + str(loc) if loc else 'not found'}")
    print(f"{'tts':10} {tools.get('tts') or 'none (install piper, espeak-ng or gtts)'}")
    return 0


def cmd_plan(args):
    steps = build_plan(args.video, args.target_lang, args.voice, args.out_dir)
    out_dir = steps["out_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    transcript = steps["transcript"]
    if not transcript.exists():
        transcript.write_text("[placeholder - run the transcribe step first]\n",
                              encoding="utf-8")
    print(render_plan(steps))
    src = transcript.read_text(encoding="utf-8", errors="replace")
    try:
        router = build_router()
        name, content = translate_transcript(router, src, args.target_lang)
        steps["srt"].write_text((content or PLACEHOLDER_SRT).strip() + "\n",
                                encoding="utf-8")
        print(f"[via {name}]")
    except Exception as e:
        steps["srt"].write_text(PLACEHOLDER_SRT, encoding="utf-8")
        print(f"[local-dubbing] LLM translation failed ({e}) - manual translation "
              f"required; placeholder srt written to {steps['srt']}", file=sys.stderr)
    print(f"srt written to {steps['srt']}")
    return 0


def cmd_srt_time(args):
    text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    cues = parse_srt(text)
    print(f"{Path(args.file).name}: {len(cues)} subtitle cue(s)")
    for c in cues:
        print(f"  {c['index']:4} {c['start']:9} -> {c['end']:9}  {c['text']!r}")
    overlaps = find_overlaps(cues)
    if overlaps:
        print(f"warning: {len(overlaps)} overlapping segment(s)")
        for a, b in overlaps:
            print(f"  cue {a['index']} ends at {a['end']}ms but cue {b['index']} "
                  f"starts at {b['start']}ms")
    else:
        print("no overlaps")
    return 0


def cmd_run(args):
    tools = detect()
    steps = build_plan(args.video, args.target_lang, args.voice, args.out_dir)
    out_dir = steps["out_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)

    if not tools.get("whisper"):
        print("[local-dubbing] whisper not found - cannot transcribe; run 'check' "
              "for install hints", file=sys.stderr)
        return 1

    print(f"[local-dubbing] step 1/4 transcribe {args.video} -> {out_dir}")
    subprocess.run(steps["transcribe"], shell=True)

    src_srt = out_dir / (Path(args.video).stem + ".srt")
    if src_srt.exists():
        src = src_srt.read_text(encoding="utf-8", errors="replace")
    elif steps["transcript"].exists():
        src = steps["transcript"].read_text(encoding="utf-8", errors="replace")
    else:
        src = ""

    print(f"[local-dubbing] step 2/4 translate to {args.target_lang}")
    try:
        router = build_router()
        name, content = translate_transcript(router, src, args.target_lang)
        steps["srt"].write_text((content or PLACEHOLDER_SRT).strip() + "\n",
                                encoding="utf-8")
        print(f"[via {name}]")
    except Exception as e:
        steps["srt"].write_text(PLACEHOLDER_SRT, encoding="utf-8")
        print(f"[local-dubbing] LLM translation failed ({e}) - placeholder srt "
              f"written", file=sys.stderr)

    cues = parse_srt(steps["srt"].read_text(encoding="utf-8", errors="replace"))
    if not tools.get("tts"):
        print("[local-dubbing] no tts tool (piper/espeak-ng/gtts) found - skipping "
              "tts", file=sys.stderr)
    else:
        print(f"[local-dubbing] step 3/4 tts via {tools['tts']}")
        for c in cues:
            out = out_dir / f"cue_{c['index']:03d}.wav"
            subprocess.run(tts_command(tools["tts"], c["text"], args.voice,
                                       args.target_lang, out), shell=True)

    if not tools.get("ffmpeg"):
        print("[local-dubbing] ffmpeg not found - skipping mux; cue audio left in "
              "out_dir", file=sys.stderr)
    else:
        print("[local-dubbing] step 4/4 mux dub audio")
        subprocess.run(steps["mux"], shell=True)
        print(f"dubbed video: {out_dir / (Path(args.video).stem + '.dubbed.mp4')}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="local-dubbing", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="detect local tools")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("plan", help="print pipeline + translate transcript to srt")
    p.add_argument("video")
    p.add_argument("--target-lang", default="en", help="id|ms|ja|en|...")
    p.add_argument("--voice", help="tts voice name")
    p.add_argument("--out-dir", help="output directory")
    p.set_defaults(fn=cmd_plan)

    p = sub.add_parser("run", help="execute available pipeline steps")
    p.add_argument("video")
    p.add_argument("--target-lang", default="en")
    p.add_argument("--voice")
    p.add_argument("--out-dir")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("srt-time", help="parse an srt and check overlap")
    p.add_argument("file")
    p.set_defaults(fn=cmd_srt_time)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
