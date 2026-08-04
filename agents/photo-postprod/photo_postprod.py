"""AI Photo Post-Prod - cull blurry/duplicate photos, presets, album curation.

Subcommands:
  cull    exact-duplicate (md5) + near-duplicate (size bucket + name similarity)
          detection with a blur-proxy score per image
  preset  per-file recommended edit table (exposure / contrast / white balance)
  album   group photos into album subfolders by date, month, or source folder
  stats   photo counts, size, duplicates, average blur proxy

Offline and stdlib-only. The PNG blur proxy uses a tiny grayscale decoder
(zlib + struct: IHDR, IDAT, scanline filters 0 and 1; other filters are
skipped gracefully). JPEGs fall back to a file-size heuristic labelled
"(estimate)". Duplicates are found by md5 (exact) or same file size plus a
similar name (near).
"""
import argparse
import hashlib
import json
import shutil
import struct
import sys
import time
import zlib
from collections import Counter
from pathlib import Path

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".bmp")
NEAR_SIM_THRESHOLD = 0.8
BLUR_PROXY_THRESHOLD = 2.0
CHUNK_SIZE = 65536


def md5_of(path):
    """Return the md5 hex digest of a file's bytes."""
    digest = hashlib.md5()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def exact_dupes(files):
    """Group files with identical md5; only groups with 2+ members returned."""
    groups = {}
    for path in files:
        groups.setdefault(md5_of(path), []).append(Path(path))
    return {h: fs for h, fs in groups.items() if len(fs) > 1}


def name_similarity(a, b):
    """Ratio of matching characters between two file names (difflib)."""
    import difflib
    return difflib.SequenceMatcher(None, Path(a).name, Path(b).name).ratio()


def near_pairs(files, sim_threshold=NEAR_SIM_THRESHOLD):
    """Pairs of files sharing a size bucket whose names are similar."""
    import os
    buckets = {}
    for path in files:
        buckets.setdefault(os.path.getsize(path), []).append(Path(path))
    pairs = []
    for group in buckets.values():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if name_similarity(a, b) >= sim_threshold:
                    pairs.append((a, b))
    return pairs


def duplicate_groups(files, sim_threshold=NEAR_SIM_THRESHOLD):
    """Connected components of near-duplicate pairs, sorted by path."""
    adj = {}
    for a, b in near_pairs(files, sim_threshold):
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    groups = []
    seen = set()
    for path in files:
        path = Path(path)
        if path in seen:
            continue
        component = []
        stack = [path]
        seen.add(path)
        while stack:
            node = stack.pop()
            component.append(node)
            for neighbor in adj.get(node, ()):
                if neighbor not in seen:
                    seen.add(neighbor)
                    stack.append(neighbor)
        if len(component) > 1:
            groups.append(sorted(component, key=str))
    return groups


def cull_plan(files, keep=0, sim_threshold=NEAR_SIM_THRESHOLD):
    """Return (kept, dupes, exact_groups, near_groups) for a cull run."""
    exact = exact_dupes(files)
    near = duplicate_groups(files, sim_threshold)
    dupes = set()
    kept_reps = set()
    for group in list(exact.values()) + near:
        n = max(1, keep)
        reps = group[:min(n, len(group))]
        kept_reps.update(reps)
        dupes.update(p for p in group if p not in reps)
    kept = [Path(f) for f in files if Path(f) not in dupes]
    return kept, sorted(dupes, key=str), exact, near


def adjacent_diff(row):
    """Mean absolute difference between adjacent pixel bytes in one row."""
    row = bytes(row)
    if len(row) < 2:
        return 0.0
    total = 0
    prev = row[0]
    for value in row[1:]:
        total += abs(value - prev)
        prev = value
    return total / (len(row) - 1)


def blur_proxy(rows):
    """Blur proxy: mean of per-row adjacent-pixel differences. High = sharp."""
    rows = list(rows)
    if not rows:
        return 0.0
    return sum(adjacent_diff(r) for r in rows) / len(rows)


def decode_png(path):
    """Decode an 8-bit grayscale PNG into a list of byte rows (filters 0/1)."""
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a png file")
    pos = 8
    width = height = bit_depth = color_type = None
    idat = b""
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            width, height, bit_depth, color_type = struct.unpack(">IIBB", payload[:10])
        elif kind == b"IDAT":
            idat += payload
        elif kind == b"IEND":
            break
        pos += 12 + length
    if width is None or bit_depth != 8 or color_type != 0:
        raise ValueError("unsupported png (needs 8-bit grayscale)")
    raw = zlib.decompress(idat)
    rows = []
    offset = 0
    for _ in range(height):
        ftype = raw[offset]
        offset += 1
        line = bytearray(raw[offset:offset + width])
        offset += width
        if ftype == 1:
            for i in range(1, width):
                line[i] = (line[i] + line[i - 1]) & 0xFF
        elif ftype != 0:
            pass
        rows.append(bytes(line))
    return rows


def jpeg_estimate(path):
    """File-size blur heuristic: smaller files are treated as blurrier."""
    size = Path(path).stat().st_size
    return round(1.0 - min(size / 2000000, 1.0), 4)


def blur_score(path):
    """Return (score, label); label is 'png', 'estimate' (JPEG) or 'unknown'."""
    suffix = Path(path).suffix.lower()
    if suffix == ".png":
        return blur_proxy(decode_png(path)), "png"
    if suffix in (".jpg", ".jpeg"):
        return jpeg_estimate(path), "estimate"
    return 0.0, "unknown"


def scan_files(directory, suffixes=IMAGE_SUFFIXES):
    """Recursively list image files under directory, sorted by path."""
    root = Path(directory)
    return sorted((p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in suffixes), key=str)


def cull_report(files, kept, dupes, exact_groups, near_groups):
    """Render the cull report: kept / duplicates / blurry counts."""
    blurry = [f for f in files if blur_score(f)[0] < BLUR_PROXY_THRESHOLD]
    lines = [
        "images scanned: {0}".format(len(files)),
        "kept: {0}".format(len(kept)),
        "duplicates: {0}".format(len(dupes)),
        "blurry: {0}".format(len(blurry)),
    ]
    if exact_groups:
        lines.append("exact-duplicate groups: {0}".format(len(exact_groups)))
    if near_groups:
        lines.append("near-duplicate groups: {0}".format(len(near_groups)))
    for f in files:
        score, label = blur_score(f)
        mark = "DUP" if Path(f) in dupes else "keep"
        lines.append("  {0:4} {1:32} sharpness={2:.3f} ({3})".format(mark, Path(f).name, score, label))
    return "\n".join(lines)


def cmd_cull(args):
    """Cull duplicates (optionally move them) and report kept/blurry counts."""
    files = scan_files(args.dir)
    if not files:
        print("no images found in {0}".format(args.dir))
        return 0
    kept, dupes, exact, near = cull_plan(files, keep=args.keep, sim_threshold=args.sim_threshold)
    print(cull_report(files, kept, dupes, exact, near))
    if args.move_dupes and dupes:
        dest = Path(args.move_dupes)
        dest.mkdir(parents=True, exist_ok=True)
        moved = 0
        for path in dupes:
            shutil.move(str(path), str(dest / path.name))
            moved += 1
        print("moved {0} duplicate(s) to {1}".format(moved, dest))
    return 0


def detect_magick(checker=None):
    """Detect ImageMagick via injected checker, env var, or PATH lookup."""
    import os
    env = os.environ.get("PHOTO_MAGICK", "").lower()
    if env in ("1", "true", "yes"):
        return True
    if checker is not None:
        return bool(checker())
    return shutil.which("magick") is not None


def recommended_edits(path):
    """Per-file preset: exposure boost, contrast, white-balance hint."""
    path = Path(path)
    rec = {"file": str(path), "exposure": "+0.0", "contrast": "0", "white_balance": "auto"}
    if path.suffix.lower() != ".png":
        rec["exposure"] = "+0.2"
        return rec
    try:
        rows = decode_png(path)
    except Exception:
        return rec
    values = [value for row in rows for value in row]
    average = (sum(values) / len(values)) if values else 0.0
    proxy = blur_proxy(rows)
    if average < 60:
        rec["exposure"] = "+0.5"
    elif average < 110:
        rec["exposure"] = "+0.3"
    elif average > 200:
        rec["exposure"] = "-0.3"
    rec["contrast"] = "+15" if proxy >= BLUR_PROXY_THRESHOLD else "-10"
    if average > 180:
        rec["white_balance"] = "cool (highlight roll-off)"
    elif average < 70:
        rec["white_balance"] = "warm (lift shadows)"
    return rec


def format_preset_table(rows):
    """Render the preset table as aligned text columns."""
    header = ("file", "exposure", "contrast", "white_balance")
    lines = ["  ".join(h.ljust(24) for h in header)]
    for row in rows:
        lines.append("  ".join(str(row[h]).ljust(24) for h in header))
    return "\n".join(lines)


def preset_commands(rows):
    """ImageMagick 'magick convert' commands for each row."""
    commands = []
    for row in rows:
        src = Path(row["file"])
        out = src.with_name(src.stem + "_edited" + src.suffix)
        commands.append('magick convert "{0}" -brightness-contrast {1},{2} "{3}"'.format(
            src, row["exposure"], row["contrast"], out))
    return commands


def cmd_preset(args):
    """Print the edit table; --apply emits magick convert commands if detected."""
    files = scan_files(args.dir)
    rows = [recommended_edits(f) for f in files]
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print(format_preset_table(rows))
    if args.apply:
        if detect_magick(getattr(args, "magick_checker", None)):
            for command in preset_commands(rows):
                print(command)
        else:
            print("ImageMagick not detected - no magick convert commands emitted")
    return 0


def group_key(path, mode, mtime=None):
    """Album group name: YYYY-MM-DD, YYYY-MM, or the parent folder name."""
    ts = mtime if mtime is not None else Path(path).stat().st_mtime
    if mode == "month":
        return time.strftime("%Y-%m", time.localtime(ts))
    if mode == "folder":
        return Path(path).parent.name
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def album_map(files, mode, mtime=None):
    """Map group name -> sorted list of member paths."""
    groups = {}
    for path in files:
        groups.setdefault(group_key(path, mode, mtime=mtime), []).append(Path(path))
    return {name: sorted(members, key=str) for name, members in sorted(groups.items())}


def cmd_album(args):
    """Print the album mapping; --apply copies files into album subfolders."""
    files = scan_files(args.dir)
    groups = album_map(files, args.by)
    for name, members in groups.items():
        print("{0}: {1} image(s)".format(name, len(members)))
        for member in members:
            print("  {0}".format(member.name))
    if args.apply:
        for name, members in groups.items():
            dest = Path(args.dir) / name
            dest.mkdir(parents=True, exist_ok=True)
            for member in members:
                shutil.copy2(str(member), str(dest / member.name))
        print("copied {0} image(s) into album subfolders under {1}".format(len(files), args.dir))
    return 0


def gather_stats(files):
    """Return a dict of library statistics."""
    counts = Counter(p.suffix.lower() for p in files)
    total_bytes = sum(p.stat().st_size for p in files)
    _, dupes, exact, near = cull_plan(files)
    scores = [blur_score(p)[0] for p in files]
    average = (sum(scores) / len(scores)) if scores else 0.0
    return {
        "files": len(files),
        "counts": dict(sorted(counts.items())),
        "total_mb": round(total_bytes / 1048576, 3),
        "dupes": len(dupes),
        "exact_groups": len(exact),
        "near_groups": len(near),
        "avg_blur": round(average, 4),
    }


def cmd_stats(args):
    """Print counts, total MB, duplicates, and average blur proxy."""
    files = scan_files(args.dir)
    stats = gather_stats(files)
    print("files: {0}".format(stats["files"]))
    for suffix, count in stats["counts"].items():
        print("  {0:8} {1}".format(suffix, count))
    print("total_mb: {0}".format(stats["total_mb"]))
    print("dupes: {0}".format(stats["dupes"]))
    print("exact_groups: {0}".format(stats["exact_groups"]))
    print("near_groups: {0}".format(stats["near_groups"]))
    print("avg_blur: {0}".format(stats["avg_blur"]))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="photo_postprod", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("cull", help="cull duplicates and blurry photos")
    p.add_argument("dir")
    p.add_argument("--keep", type=int, default=0, help="keep up to N per duplicate group")
    p.add_argument("--move-dupes", help="move duplicates into this directory")
    p.add_argument("--sim-threshold", type=float, default=NEAR_SIM_THRESHOLD)

    p = sub.add_parser("preset", help="recommended per-file edit table")
    p.add_argument("dir")
    p.add_argument("--auto", action="store_true", help="compute the edit table")
    p.add_argument("--apply", action="store_true", help="emit magick convert commands")
    p.add_argument("--json", action="store_true", help="emit the table as JSON")

    p = sub.add_parser("album", help="group photos into albums")
    p.add_argument("dir")
    p.add_argument("--by", choices=("date", "month", "folder"), default="date")
    p.add_argument("--apply", action="store_true", help="copy into album subfolders")

    p = sub.add_parser("stats", help="photo library statistics")
    p.add_argument("dir")

    args = parser.parse_args(argv)

    if args.cmd == "cull":
        return cmd_cull(args)
    if args.cmd == "preset":
        return cmd_preset(args)
    if args.cmd == "album":
        return cmd_album(args)
    if args.cmd == "stats":
        return cmd_stats(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
