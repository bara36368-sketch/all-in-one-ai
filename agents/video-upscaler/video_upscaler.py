"""Video Upscaler - detect upscaling tools and print/run command pipelines.

Pipeline: ffmpeg extract frames -> realesrgan/waifu2x upscale -> ffmpeg
re-encode with libx265 (crf per mode). When no upscaler binary is on PATH
(or --no-upscaler is given) it prints an ffmpeg-only lanczos + sharpen
fallback. Stdlib only; paths are passed through shlex.quote so pipelines
can be copied into a shell.
"""
import argparse
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TARGETS = {
    "2k": (2560, 1440),
    "4k": (3840, 2160),
    "8k": (7680, 4320),
}

UPSCALERS = (
    "realesrgan-ncnn-vulkan",
    "realesrgan",
    "waifu2x-ncnn-vulkan",
    "waifu2x",
    "waifu2x-caffe",
)

MODES = {
    "fast": {"crf": 26, "preset": "veryfast"},
    "quality": {"crf": 18, "preset": "slow"},
}

VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi")


def which(name):
    return shutil.which(name)


def find_upscaler():
    for name in UPSCALERS:
        if which(name):
            return name
    return None


def detect_tools():
    return {
        "ffmpeg": which("ffmpeg"),
        "ffprobe": which("ffprobe"),
        "upscaler": find_upscaler(),
    }


def run_probe(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=30)


def _probe_ffprobe(video):
    if not which("ffprobe"):
        return None
    cmd = [which("ffprobe"), "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", video]
    try:
        proc = run_probe(cmd)
        if proc.returncode != 0:
            return None
        w, h = proc.stdout.strip().split("x")
        return int(w), int(h)
    except Exception:
        return None


def build_plan(video, target="4k", mode="fast", width=None, height=None,
               no_upscaler=False, probe_fn=None):
    probe_fn = probe_fn or _probe_ffprobe
    try:
        detected = probe_fn(video)
    except Exception:
        detected = None
    if detected:
        src_w, src_h = int(detected[0]), int(detected[1])
        via = "ffprobe"
    elif width and height:
        src_w, src_h = int(width), int(height)
        via = "fallback --width/--height"
    else:
        src_w, src_h = 0, 0
        via = "unknown"

    if target not in TARGETS:
        target = "4k"
    tgt_w, tgt_h = TARGETS[target]
    sx = tgt_w / src_w if src_w else 0.0
    sy = tgt_h / src_h if src_h else 0.0

    upscaler = find_upscaler()
    use_upscaler = bool(upscaler) and not no_upscaler
    crf = MODES[mode]["crf"]
    preset = MODES[mode]["preset"]

    stem = Path(video).stem
    frames_dir = str(Path(video).with_name(stem + "_frames"))
    out_frames_dir = str(Path(video).with_name(stem + "_frames_out"))
    out_video = str(Path(video).with_name(stem + "_upscaled.mp4"))

    stages = []
    dirs = []
    if use_upscaler:
        frame_pat = str(Path(frames_dir) / "frame_%06d.png")
        up_pat = str(Path(out_frames_dir) / "frame_%06d.png")
        extract = "ffmpeg -y -i {0} -vsync 0 {1}".format(shlex.quote(video), shlex.quote(frame_pat))
        stages.append({"name": "extract", "tool": "ffmpeg extract frames", "cmd": extract})
        up = "{0} -i {1} -o {2} -s 4 -n realesr-animevideov3".format(
            upscaler, shlex.quote(frame_pat), shlex.quote(up_pat))
        stages.append({"name": "upscale", "tool": "{0} 4x upscale".format(upscaler), "cmd": up})
        dirs = [frames_dir, out_frames_dir]
        encode_in = up_pat
    else:
        encode_in = video

    filter_chain = "scale={0}:{1}:flags=lanczos,unsharp=5:5:1.0".format(tgt_w, tgt_h)
    encode = ("ffmpeg -y -i {0} -vf \"{1}\" -c:v libx265 -crf {2} -preset {3} "
              "-pix_fmt yuv420p {4}").format(
        shlex.quote(encode_in), filter_chain, crf, preset, shlex.quote(out_video))
    stages.append({"name": "encode", "tool": "libx265 re-encode", "cmd": encode})

    return {
        "source": {"width": src_w, "height": src_h, "via": via},
        "target": {"width": tgt_w, "height": tgt_h, "name": target},
        "scale_x": sx,
        "scale_y": sy,
        "mode": mode,
        "crf": crf,
        "preset": preset,
        "upscaler": upscaler if use_upscaler else None,
        "stages": stages,
        "commands": [st["cmd"] for st in stages],
        "dirs": dirs,
        "out": out_video,
    }


def format_plan(video, plan):
    src = plan["source"]
    tgt = plan["target"]
    lines = [
        "[video-upscaler] plan: {0}".format(video),
        "  detected: {0}x{1} ({2})".format(src["width"], src["height"], src["via"]),
        "  target:   {0}x{1} ({2})".format(tgt["width"], tgt["height"], tgt["name"]),
        "  scale:    {0:.2f} x {1:.2f}".format(plan["scale_x"], plan["scale_y"]),
        "  upscaler: {0}".format(plan["upscaler"] or "none - ffmpeg lanczos fallback"),
        "  pipeline:",
    ]
    for i, st in enumerate(plan["stages"], 1):
        lines.append("    {0}) {1}".format(i, st["tool"]))
        lines.append("       {0}".format(st["cmd"]))
    return "\n".join(lines)


def list_videos(dirpath):
    root = Path(dirpath)
    if not root.is_dir():
        return []
    return [p for p in sorted(root.iterdir())
            if p.is_file() and p.suffix.lower() in VIDEO_EXTS]


def exec_command(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True)


def run_video(video, target="4k", mode="fast", width=None, height=None,
              no_upscaler=False, probe_fn=None, exec_fn=None):
    if not Path(video).exists():
        print("[video-upscaler] error: file not found: {0}".format(video), file=sys.stderr)
        return 1
    tools = detect_tools()
    if not tools["ffmpeg"]:
        print("[video-upscaler] error: ffmpeg is required but was not found on PATH", file=sys.stderr)
        return 1
    plan = build_plan(video, target=target, mode=mode, width=width,
                      height=height, no_upscaler=no_upscaler, probe_fn=probe_fn)
    if not plan["source"]["width"]:
        print("[video-upscaler] error: cannot determine source resolution - "
              "ffprobe missing and no --width/--height given", file=sys.stderr)
        return 1
    exec_fn = exec_fn or exec_command
    for d in plan["dirs"]:
        Path(d).mkdir(parents=True, exist_ok=True)
    for st in plan["stages"]:
        print("[video-upscaler] running: {0}".format(st["tool"]))
        proc = exec_fn(st["cmd"])
        if proc is not None and getattr(proc, "returncode", 0) != 0:
            print("[video-upscaler] error: stage failed - {0}".format(st["tool"]), file=sys.stderr)
            return 1
    print("[video-upscaler] done: {0}".format(plan["out"]))
    return 0


def cmd_check(args):
    tools = detect_tools()
    for name, path in tools.items():
        print("[video-upscaler] {0:10} {1}".format(name, path or "MISSING"))
    if tools["upscaler"] is None:
        print("[video-upscaler] no upscaler binary found - plan will use the ffmpeg lanczos fallback")
    if tools["ffmpeg"] is None:
        print("[video-upscaler] warning: ffmpeg is required for plan/run")
    return 0 if (tools["ffmpeg"] and tools["ffprobe"]) else 1


def cmd_plan(args):
    if not Path(args.video).exists():
        print("[video-upscaler] error: file not found: {0}".format(args.video), file=sys.stderr)
        return 1
    plan = build_plan(args.video, target=args.target, mode=args.mode,
                      width=args.width, height=args.height,
                      no_upscaler=args.no_upscaler)
    print(format_plan(args.video, plan))
    return 0


def cmd_run(args):
    return run_video(args.video, target=args.target, mode=args.mode,
                     width=args.width, height=args.height,
                     no_upscaler=args.no_upscaler)


def cmd_batch(args):
    videos = list_videos(args.dir)
    if not videos:
        print("[video-upscaler] no video files found in {0}".format(args.dir))
        return 1
    for video in videos:
        plan = build_plan(str(video), target=args.target, mode=args.mode,
                          width=args.width, height=args.height,
                          no_upscaler=args.no_upscaler)
        print(format_plan(str(video), plan))
        print()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="video-upscaler", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="detect ffmpeg/ffprobe/upscaler binaries")

    p = sub.add_parser("plan", help="probe resolution and print the upscale pipeline")
    p.add_argument("video")
    p.add_argument("--target", choices=("4k", "8k", "2k"), default="4k")
    p.add_argument("--mode", choices=("fast", "quality"), default="fast")
    p.add_argument("--width", type=int, help="source width fallback when ffprobe is missing")
    p.add_argument("--height", type=int, help="source height fallback when ffprobe is missing")
    p.add_argument("--no-upscaler", action="store_true", help="use the ffmpeg-only fallback")

    p = sub.add_parser("run", help="execute the upscale pipeline")
    p.add_argument("video")
    p.add_argument("--target", choices=("4k", "8k", "2k"), default="4k")
    p.add_argument("--mode", choices=("fast", "quality"), default="fast")
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--no-upscaler", action="store_true")

    p = sub.add_parser("batch", help="plan every video file in a directory")
    p.add_argument("dir")
    p.add_argument("--target", choices=("4k", "8k", "2k"), default="4k")
    p.add_argument("--mode", choices=("fast", "quality"), default="fast")
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--no-upscaler", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "batch":
        return cmd_batch(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
