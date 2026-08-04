"""Audio Repair - de-bleed + noise cleanup orchestrator.

Pipeline stages: highpass 80 Hz -> de-ess -> RNNoise noise reduction
(noise profile or sampled duration) -> optional demucs vocal isolation
in voice mode. Each stage is printed as an exact command plus a one-line
human explanation. Stdlib only.
"""
import argparse
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TOOLS = ("ffmpeg", "sox", "rnnoise", "demucs")

DEFAULT_NOISE_SECONDS = 5.0


def which(name):
    return shutil.which(name)


def detect_tools():
    return {name: which(name) for name in TOOLS}


def run_probe(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=30)


def _probe_ffprobe_duration(audio):
    if not which("ffprobe"):
        return None
    cmd = [which("ffprobe"), "-v", "error", "-show_entries", "format=duration",
           "-of", "csv=p=0", audio]
    try:
        proc = run_probe(cmd)
        if proc.returncode != 0:
            return None
        return float(proc.stdout.strip())
    except Exception:
        return None


def resolve_duration(audio, duration=None, probe_fn=None):
    if duration:
        return float(duration)
    total = _probe_ffprobe_duration(audio) if probe_fn is None else probe_fn(audio)
    if total:
        return min(DEFAULT_NOISE_SECONDS, float(total))
    return DEFAULT_NOISE_SECONDS


def build_plan(audio, noise_profile=None, mode="auto", duration=None, probe_fn=None):
    if mode not in ("voice", "music", "auto"):
        mode = "auto"
    if duration is None and noise_profile is None:
        duration = resolve_duration(audio, probe_fn=probe_fn)
    stem = Path(audio).stem
    out_root = Path(audio).with_name(stem + "_repair")

    stages = []

    hp = str(out_root / "1_highpass.wav")
    stages.append({
        "name": "highpass",
        "cmd": "ffmpeg -y -i {0} -af highpass=f=80 {1}".format(
            shlex.quote(audio), shlex.quote(hp)),
        "explain": "highpass 80 Hz removes rumble, hum and sub-bass bleed",
    })

    de = str(out_root / "2_deessed.wav")
    stages.append({
        "name": "de-ess",
        "cmd": "ffmpeg -y -i {0} -af highpass=f=5000,acompressor=threshold=0.15:ratio=6:attack=5:release=100 {1}".format(
            shlex.quote(hp), shlex.quote(de)),
        "explain": "de-ess tames sibilance on the upper vocal band",
    })

    ns = str(out_root / "3_denoised.wav")
    if noise_profile:
        stages.append({
            "name": "rnnoise",
            "cmd": "ffmpeg -y -i {0} -af \"arnndn=model={1}\" {2}".format(
                shlex.quote(de), noise_profile, shlex.quote(ns)),
            "explain": "RNNoise noise reduction using noise profile {0}".format(noise_profile),
        })
    else:
        sample = str(out_root / "noise_sample.wav")
        stages.append({
            "name": "noise-sample",
            "cmd": "ffmpeg -y -ss 0 -t {0} -i {1} -ar 48000 {2}".format(
                duration, shlex.quote(audio), shlex.quote(sample)),
            "explain": "sample {0}s of input as the noise reference".format(duration),
        })
        stages.append({
            "name": "rnnoise",
            "cmd": "ffmpeg -y -i {0} -af arnndn=model=rnnoise.rnnn {1}".format(
                shlex.quote(de), shlex.quote(ns)),
            "explain": "RNNoise noise reduction using the {0}s noise sample".format(duration),
        })

    if mode == "voice":
        stages.append({
            "name": "demucs",
            "cmd": "demucs --two-stems=vocals -o {0} {1}".format(
                shlex.quote(str(out_root)), shlex.quote(audio)),
            "explain": "demucs isolates the vocal stem (voice mode)",
        })

    return {
        "stages": stages,
        "mode": mode,
        "noise_profile": noise_profile,
        "duration": duration,
        "out": str(out_root),
        "dirs": [str(out_root)],
    }


def format_plan(audio, plan):
    lines = [
        "[audio-repair] plan: {0}".format(audio),
        "  mode:     {0}".format(plan["mode"]),
        "  stages:   {0}".format(len(plan["stages"])),
    ]
    for i, st in enumerate(plan["stages"], 1):
        lines.append("    {0}) {1}".format(i, st["name"]))
        lines.append("       {0}".format(st["cmd"]))
        lines.append("       ({0})".format(st["explain"]))
    return "\n".join(lines)


def exec_command(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True)


def repair_audio(audio, out=None, dry_run=False, noise_profile=None, mode="auto",
                 duration=None, probe_fn=None, run_fn=None):
    if not Path(audio).exists():
        print("[audio-repair] error: file not found: {0}".format(audio), file=sys.stderr)
        return 1
    tools = detect_tools()
    if not tools["ffmpeg"]:
        print("[audio-repair] error: ffmpeg is required but was not found on PATH", file=sys.stderr)
        return 1
    plan = build_plan(audio, noise_profile=noise_profile, mode=mode,
                      duration=duration, probe_fn=probe_fn)
    if dry_run:
        print("[audio-repair] dry-run: would run {0} stage(s)".format(len(plan["stages"])))
        for i, st in enumerate(plan["stages"], 1):
            print("  {0}) {1}".format(i, st["cmd"]))
        return 0
    run_fn = run_fn or exec_command
    for d in plan["dirs"]:
        Path(d).mkdir(parents=True, exist_ok=True)
    for st in plan["stages"]:
        print("[audio-repair] stage: {0}".format(st["name"]))
        proc = run_fn(st["cmd"])
        if proc is not None and getattr(proc, "returncode", 0) != 0:
            print("[audio-repair] error: stage failed - {0}".format(st["name"]), file=sys.stderr)
            return 1
    print("[audio-repair] done: {0}".format(out or plan["out"]))
    return 0


def profile_commands(audio, start, length):
    stem = Path(audio).stem
    prof = str(Path(audio).with_name(stem + "_noise.prof"))
    sample = str(Path(audio).with_name(stem + "_noise.wav"))
    sox_cmd = "sox {0} -n trim {1} {2} noiseprof {3}".format(
        shlex.quote(audio), start, length, shlex.quote(prof))
    ff_cmd = "ffmpeg -y -ss {0} -t {1} -i {2} -af highpass=f=200 {3}".format(
        start, length, shlex.quote(audio), shlex.quote(sample))
    return sox_cmd, ff_cmd


def cmd_check(args):
    tools = detect_tools()
    for name in TOOLS:
        print("[audio-repair] {0:8} {1}".format(name, tools[name] or "MISSING"))
    return 0 if tools["ffmpeg"] else 1


def cmd_plan(args):
    if not Path(args.audio).exists():
        print("[audio-repair] error: file not found: {0}".format(args.audio), file=sys.stderr)
        return 1
    plan = build_plan(args.audio, noise_profile=args.noise_profile,
                      mode=args.mode, duration=args.duration)
    print(format_plan(args.audio, plan))
    return 0


def cmd_repair(args):
    return repair_audio(args.audio, out=args.out, dry_run=args.dry_run,
                        noise_profile=args.noise_profile, mode=args.mode,
                        duration=args.duration)


def cmd_profile(args):
    sox_cmd, ff_cmd = profile_commands(args.audio, args.start, args.len)
    print("[audio-repair] sox noiseprof:")
    print("  " + sox_cmd)
    print("[audio-repair] ffmpeg noise sample:")
    print("  " + ff_cmd)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="audio-repair", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="detect ffmpeg/sox/rnnoise/demucs binaries")

    p = sub.add_parser("plan", help="print the repair stage pipeline")
    p.add_argument("audio")
    p.add_argument("--noise-profile", help="rnnoise model or noise reference file")
    p.add_argument("--mode", choices=("voice", "music", "auto"), default="auto")
    p.add_argument("--duration", type=float, help="seconds of audio to sample for noise")

    p = sub.add_parser("repair", help="execute the repair chain")
    p.add_argument("audio")
    p.add_argument("--out", help="final output path")
    p.add_argument("--dry-run", action="store_true", help="print the chain without running it")
    p.add_argument("--noise-profile")
    p.add_argument("--mode", choices=("voice", "music", "auto"), default="auto")
    p.add_argument("--duration", type=float)

    p = sub.add_parser("profile", help="print the sox noiseprof / ffmpeg noise snippet")
    p.add_argument("audio")
    p.add_argument("start", type=float, help="noise sample start offset in seconds")
    p.add_argument("len", type=float, help="noise sample length in seconds")

    args = parser.parse_args(argv)

    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "repair":
        return cmd_repair(args)
    if args.cmd == "profile":
        return cmd_profile(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
