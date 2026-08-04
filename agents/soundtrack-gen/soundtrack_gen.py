"""AI Soundtrack Gen - per-scene music + SFX prompts with mood/tempo control.

Subcommands:
  cue      build a scene list (from --scenes or a CSV) and write cue.json
  plan     recommendation cards from a built-in music-theory KB
  prompts  ready-to-paste text prompts or Suno/Udio parameter JSON
  render   procedural tone-loop commands (sox synth) when ffmpeg + sox exist

Offline and stdlib-only. The music-theory KB maps mood -> bpm range,
scale/mode, instrument palette, loudness target, and a generation prompt.
No LLM call is needed for the built-in KB.
"""
import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

DEFAULT_MOOD = {
    "bpm": (100, 120),
    "scale": "minor",
    "palette": ["strings", "pads"],
    "loudness": "-12 LUFS",
}

MUSIC_KB = {
    "epic": {"bpm": (120, 140), "scale": "minor", "palette": ["brass", "drums"], "loudness": "-8 LUFS"},
    "calm": {"bpm": (60, 80), "scale": "major/ambient", "palette": ["pads", "soft piano"], "loudness": "-18 LUFS"},
    "tension": {"bpm": (90, 110), "scale": "minor/dissonant", "palette": ["drones", "pulsing bass", "piano stabs"], "loudness": "-14 LUFS"},
    "happy": {"bpm": (110, 130), "scale": "major", "palette": ["guitar", "ukulele"], "loudness": "-10 LUFS"},
    "sad": {"bpm": (70, 90), "scale": "minor", "palette": ["piano", "strings"], "loudness": "-16 LUFS"},
    "action": {"bpm": (140, 170), "scale": "minor", "palette": ["electronic", "percussion"], "loudness": "-6 LUFS"},
}

MOOD_STYLES = {
    "epic": "cinematic trailer brass",
    "calm": "ambient chillout",
    "tension": "dark suspense score",
    "happy": "upbeat acoustic indie",
    "sad": "emotional piano ballad",
    "action": "electronic action track",
}

MOOD_SFX = {
    "epic": "whooshes, distant horn calls, crowd swell",
    "calm": "soft air, gentle rain, distant birdsong",
    "tension": "sub-bass pulses, metallic dings, creeping drones",
    "happy": "light chimes, bright glockenspiel, laughter ambience",
    "sad": "slow piano decays, warm vinyl crackle, soft wind",
    "action": "impact hits, risers, mechanical whirs, gun-cock clicks",
}


def parse_scenes_flag(spec):
    """Parse a comma-separated scene spec: 'name:start-end:mood'."""
    scenes = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        name, rng, mood = part.split(":")
        start_s, end_s = rng.split("-")
        scenes.append({
            "name": name.strip(),
            "start": float(start_s),
            "end": float(end_s),
            "mood": mood.strip(),
        })
    return scenes


def parse_scenes_csv(path):
    """Parse a CSV with header: name,start,end,mood."""
    scenes = []
    with open(path, "r", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            scenes.append({
                "name": row["name"].strip(),
                "start": float(row["start"]),
                "end": float(row["end"]),
                "mood": row["mood"].strip(),
            })
    return scenes


def find_overlaps(scenes):
    """Return pairs of scene names whose time ranges overlap."""
    pairs = []
    for i in range(len(scenes)):
        for j in range(i + 1, len(scenes)):
            a, b = scenes[i], scenes[j]
            if a["start"] < b["end"] and b["start"] < a["end"]:
                pairs.append((a["name"], b["name"]))
    return pairs


def kb_entry(mood):
    """Music-theory KB entry for a mood, falling back to DEFAULT_MOOD."""
    return MUSIC_KB.get(mood.lower(), DEFAULT_MOOD)


def build_prompt(scene, entry):
    """Generation prompt for one scene from its mood entry."""
    lo, hi = entry["bpm"]
    return "{name}: {mood} underscore, {lo}-{hi} bpm, {scale} tonality, instruments {palette}, ambient bed for {start:.0f}-{end:.0f}s".format(
        name=scene["name"], mood=scene["mood"], lo=lo, hi=hi,
        scale=entry["scale"], palette=", ".join(entry["palette"]),
        start=scene["start"], end=scene["end"])


def build_sfx(scene):
    """SFX prompt for a scene's mood."""
    return MOOD_SFX.get(scene["mood"].lower(), "subtle foley, room tone")


def plan_cards(cue):
    """Build one recommendation card per scene."""
    cards = []
    for scene in cue["scenes"]:
        entry = kb_entry(scene["mood"])
        cards.append({
            "name": scene["name"],
            "mood": scene["mood"],
            "bpm": entry["bpm"],
            "scale": entry["scale"],
            "palette": entry["palette"],
            "loudness": entry["loudness"],
            "duration": scene["end"] - scene["start"],
            "prompt": build_prompt(scene, entry),
            "sfx": build_sfx(scene),
        })
    return cards


def prompts_txt(cards):
    """Ready-to-paste text prompts including SFX lines."""
    blocks = []
    for card in cards:
        blocks.append("[{name}]\n{prompt}\nSFX: {sfx}".format(
            name=card["name"], prompt=card["prompt"], sfx=card["sfx"]))
    return "\n\n".join(blocks)


def prompts_suno(cards):
    """Suno/Udio parameter objects with exact keys."""
    out = []
    for card in cards:
        lo, hi = card["bpm"]
        out.append({
            "prompt": card["prompt"],
            "style": MOOD_STYLES.get(card["mood"].lower(), "generic cinematic"),
            "bpm": (lo + hi) // 2,
            "duration": round(card["duration"], 1),
            "instrumental": True,
        })
    return out


def tone_loop_commands(scenes):
    """sox synth tone-loop commands (sine/saw bed at the scene bpm)."""
    commands = []
    for scene in scenes:
        entry = kb_entry(scene["mood"])
        lo, hi = entry["bpm"]
        bpm = (lo + hi) // 2
        dur = max(scene["end"] - scene["start"], 1.0)
        wave = "sawtooth" if scene["mood"].lower() in ("epic", "action", "tension") else "sine"
        freq = round(bpm / 60.0, 3)
        commands.append('sox -n "{name}_bed.wav" synth {dur:.1f} {wave} {freq} fade 0 {dur:.1f} 1'.format(
            name=scene["name"], dur=dur, wave=wave, freq=freq))
    return commands


def detect_tools(checker=None):
    """Return (ffmpeg_found, sox_found) via injected checker or PATH lookup."""
    if checker is not None:
        ffmpeg, sox = checker()
        return bool(ffmpeg), bool(sox)
    return bool(shutil.which("ffmpeg")), bool(shutil.which("sox"))


def load_cue(path):
    """Load cue.json and require at least one scene."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not data.get("scenes"):
        raise ValueError("cue.json has no scenes")
    return data


def write_cue(scenes, out_dir):
    """Write cue.json into out_dir and return its path."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "cue.json"
    out.write_text(json.dumps({"scenes": scenes}, indent=2), encoding="utf-8")
    return out


def cmd_cue(args):
    """Parse scenes (flag or CSV), warn on overlaps, write cue.json."""
    if args.scenes:
        scenes = parse_scenes_flag(args.scenes)
    elif args.file:
        scenes = parse_scenes_csv(args.file)
    else:
        raise SystemExit("error: provide --scenes or a CSV file")
    if not scenes:
        raise SystemExit("error: no scenes parsed")
    for a, b in find_overlaps(scenes):
        print("[warn] overlapping scenes: {0} vs {1}".format(a, b), file=sys.stderr)
    out = write_cue(scenes, args.out_dir or str(Path.cwd()))
    print("wrote {0} with {1} scene(s)".format(out, len(scenes)))
    return 0


def cmd_plan(args):
    """Print one recommendation card per scene."""
    cue = load_cue(args.cue)
    for card in plan_cards(cue):
        lo, hi = card["bpm"]
        print("[{name}] {mood}".format(name=card["name"], mood=card["mood"]))
        print("  bpm: {lo}-{hi}   scale: {scale}   loudness: {loudness}".format(
            lo=lo, hi=hi, scale=card["scale"], loudness=card["loudness"]))
        print("  palette: {0}".format(", ".join(card["palette"])))
        print("  prompt: {0}".format(card["prompt"]))
        print("  sfx: {0}".format(card["sfx"]))
        print()
    return 0


def cmd_prompts(args):
    """Dump ready-to-paste prompts as text or Suno/Udio parameters."""
    cue = load_cue(args.cue)
    cards = plan_cards(cue)
    if args.format == "suno-params":
        print(json.dumps(prompts_suno(cards), indent=2))
    else:
        print(prompts_txt(cards))
    return 0


def cmd_render(args):
    """Print sox tone-loop commands, or a fallback hint without tools."""
    cue = load_cue(args.cue)
    ffmpeg, sox = detect_tools(getattr(args, "tool_checker", None))
    if ffmpeg and sox:
        for command in tone_loop_commands(cue["scenes"]):
            print(command)
    else:
        print("use Suno/Udio with the prompts above")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="soundtrack_gen", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("cue", help="write cue.json from --scenes or a CSV file")
    p.add_argument("file", nargs="?", help="CSV with header: name,start,end,mood")
    p.add_argument("--scenes", help='e.g. "intro:0-10:epic,menu:10-30:calm"')
    p.add_argument("--out-dir", help="directory to write cue.json (default cwd)")

    p = sub.add_parser("plan", help="per-scene recommendation cards")
    p.add_argument("cue", help="path to cue.json")

    p = sub.add_parser("prompts", help="dump ready-to-paste prompts")
    p.add_argument("cue", help="path to cue.json")
    p.add_argument("--format", choices=("txt", "suno-params"), default="txt")

    p = sub.add_parser("render", help="procedural tone-loop commands (sox/ffmpeg)")
    p.add_argument("--cue", required=True, help="path to cue.json")

    args = parser.parse_args(argv)

    if args.cmd == "cue":
        return cmd_cue(args)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "prompts":
        return cmd_prompts(args)
    if args.cmd == "render":
        return cmd_render(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
