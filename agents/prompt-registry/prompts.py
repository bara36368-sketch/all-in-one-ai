"""Prompt Registry - CLI-first, git-native registry of prompts/agents/skills.

Each entry keeps its current body in `<name>.md`, metadata plus full version
history in `<name>.json`, and versioned bodies in `<name>.versions/<n>.md`.
Drift detection recomputes the sha256 of every current body and compares it
with the stored checksum; rollback restores any historical version. The
registry dir is meant to live in a git repo, so version history is both
auditable and recoverable.

Registry location (first match wins):
  --registry PATH, then PROMPT_REGISTRY, then ~/.all-in-one-ai/prompts

Commands:
  prompt add <name> <file.md>
  prompt list
  prompt get <name>
  prompt history <name>
  prompt diff <name> <old> [<new>]
  prompt rollback <name> <version>
  prompt drift
  prompt verify <name>
"""
import argparse
import datetime
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def default_registry():
    env_path = os.environ.get("PROMPT_REGISTRY")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".all-in-one-ai" / "prompts"


def resolve_registry(flag):
    """Resolve the registry dir: flag, then env, then default."""
    if flag:
        return Path(flag).expanduser()
    return default_registry()


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def sha256_hex(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def entry_meta_path(reg, name):
    return Path(reg) / f"{name}.json"


def entry_body_path(reg, name):
    return Path(reg) / f"{name}.md"


def version_body_path(reg, name, version):
    return Path(reg) / f"{name}.versions" / f"{version}.md"


def load_meta(reg, name):
    """Load an entry's metadata; missing/corrupt files return None."""
    p = entry_meta_path(reg, name)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def save_meta(reg, name, meta):
    p = entry_meta_path(reg, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def store_version(reg, name, meta, body):
    """Persist body as current + versioned snapshot; keeps meta consistent."""
    reg = Path(reg)
    reg.mkdir(parents=True, exist_ok=True)
    entry_body_path(reg, name).write_text(body, encoding="utf-8")
    version_path = version_body_path(reg, name, meta["version"])
    version_path.parent.mkdir(parents=True, exist_ok=True)
    version_path.write_text(body, encoding="utf-8")
    save_meta(reg, name, meta)


def cmd_add(args):
    reg = resolve_registry(args.registry)
    src = Path(args.file)
    if not src.is_file():
        print(f"file not found: {args.file}")
        return 1
    body = src.read_text(encoding="utf-8", errors="replace")
    meta = load_meta(reg, args.name)
    if meta is None:
        meta = {"name": args.name, "version": 1, "created_at": now_iso(),
                "sha256": sha256_hex(body), "history": []}
    else:
        meta["version"] = meta.get("version", 0) + 1
        meta["sha256"] = sha256_hex(body)
    meta.setdefault("history", [])
    meta["history"].append({"version": meta["version"], "sha256": sha256_hex(body),
                            "created_at": now_iso()})
    store_version(reg, args.name, meta, body)
    print(f"added '{args.name}' v{meta['version']} to {reg}")
    return 0


def cmd_get(args):
    reg = resolve_registry(args.registry)
    meta = load_meta(reg, args.name)
    p = entry_body_path(reg, args.name)
    if meta is None or not p.is_file():
        print(f"not found: {args.name}")
        return 1
    print(p.read_text(encoding="utf-8").rstrip())
    print("")
    print(f"version: {meta['version']}")
    print(f"sha256: {meta['sha256']}")
    return 0


def cmd_list(args):
    reg = Path(resolve_registry(args.registry))
    if not reg.is_dir():
        print("(registry is empty)")
        return 0
    entries = []
    for p in sorted(reg.glob("*.json")):
        meta = load_meta(reg, p.stem)
        if meta is not None:
            entries.append((p.stem, meta))
    if not entries:
        print("(registry is empty)")
        return 0
    for name, meta in entries:
        print(f"{name:24} v{meta['version']:4} sha256:{meta['sha256'][:8]}")
    return 0


def cmd_history(args):
    reg = resolve_registry(args.registry)
    meta = load_meta(reg, args.name)
    if meta is None:
        print(f"not found: {args.name}")
        return 1
    for h in meta["history"]:
        print(f"v{h['version']}  {h['created_at']}  {h['sha256'][:12]}")
    print(f"{len(meta['history'])} version(s)")
    return 0


def lcs(a, b):
    """DP table for the longest common subsequence of two line lists."""
    n, m = len(a), len(b)
    table = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if a[i] == b[j]:
                table[i][j] = table[i + 1][j + 1] + 1
            else:
                table[i][j] = max(table[i + 1][j], table[i][j + 1])
    return table


def lcs_diff(old_text, new_text):
    """Minimal LCS-based diff; lines prefixed with ' ', '-', or '+'."""
    a = old_text.splitlines()
    b = new_text.splitlines()
    table = lcs(a, b)
    out = []
    i = j = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            out.append(" " + a[i])
            i += 1
            j += 1
        elif table[i + 1][j] >= table[i][j + 1]:
            out.append("-" + a[i])
            i += 1
        else:
            out.append("+" + b[j])
            j += 1
    while i < len(a):
        out.append("-" + a[i])
        i += 1
    while j < len(b):
        out.append("+" + b[j])
        j += 1
    return "\n".join(out)


def cmd_diff(args):
    reg = resolve_registry(args.registry)
    meta = load_meta(reg, args.name)
    if meta is None:
        print(f"not found: {args.name}")
        return 1
    old_path = version_body_path(reg, args.name, args.old)
    if not old_path.is_file():
        print(f"version {args.old} not found for '{args.name}'")
        return 1
    if args.new is None:
        new_path = entry_body_path(reg, args.name)
    else:
        new_path = version_body_path(reg, args.name, args.new)
    if not new_path.is_file():
        print(f"version {args.new} not found for '{args.name}'")
        return 1
    old_text = old_path.read_text(encoding="utf-8")
    new_text = new_path.read_text(encoding="utf-8")
    print(lcs_diff(old_text, new_text))
    return 0


def cmd_rollback(args):
    reg = resolve_registry(args.registry)
    meta = load_meta(reg, args.name)
    if meta is None:
        print(f"not found: {args.name}")
        return 1
    try:
        version = int(args.version)
    except ValueError:
        print(f"invalid version: {args.version}")
        return 1
    src = version_body_path(reg, args.name, version)
    if not src.is_file():
        print(f"version {version} not found for '{args.name}'")
        return 1
    body = src.read_text(encoding="utf-8")
    meta["version"] = meta.get("version", 0) + 1
    meta["sha256"] = sha256_hex(body)
    meta["history"].append({"version": meta["version"], "sha256": sha256_hex(body),
                            "created_at": now_iso()})
    store_version(reg, args.name, meta, body)
    print(f"rolled '{args.name}' back to v{version} -> now v{meta['version']}")
    return 0


def drift_check(reg):
    """Return (name, stored_sha, actual_sha) for every drifted entry."""
    reg = Path(reg)
    out = []
    if not reg.is_dir():
        return out
    for p in sorted(reg.glob("*.json")):
        name = p.stem
        meta = load_meta(reg, name)
        body_path = entry_body_path(reg, name)
        if meta is None or not body_path.is_file():
            continue
        actual = sha256_hex(body_path.read_text(encoding="utf-8"))
        if actual != meta.get("sha256"):
            out.append((name, meta.get("sha256", "-"), actual))
    return out


def cmd_drift(args):
    reg = resolve_registry(args.registry)
    drifted = drift_check(reg)
    if not drifted:
        print("no drift detected")
        return 0
    for name, stored, actual in drifted:
        print(f"{name}: stored {stored[:12]} != actual {actual[:12]}")
    print(f"{len(drifted)} drifted entr(y/ies)")
    return 1


def verify_entry(reg, name):
    """Return (ok, message) for one entry's checksum check."""
    meta = load_meta(reg, name)
    body_path = entry_body_path(reg, name)
    if meta is None or not body_path.is_file():
        return False, f"not found: {name}"
    actual = sha256_hex(body_path.read_text(encoding="utf-8"))
    if actual != meta.get("sha256"):
        return False, (f"{name}: checksum mismatch "
                       f"(stored {meta.get('sha256', '-')[:12]}, actual {actual[:12]})")
    return True, f"{name}: ok (v{meta.get('version')})"


def cmd_verify(args):
    ok, msg = verify_entry(resolve_registry(args.registry), args.name)
    print(msg)
    return 0 if ok else 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="prompt", description=__doc__)
    parser.add_argument("--registry", help="registry directory "
                        "(default: ~/.all-in-one-ai/prompts or PROMPT_REGISTRY)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add", help="add or update an entry")
    p.add_argument("name")
    p.add_argument("file", help="path to a .md file with the prompt body")

    sub.add_parser("list", help="list entries")

    p = sub.add_parser("get", help="show current body + metadata")
    p.add_argument("name")

    p = sub.add_parser("history", help="show version history")
    p.add_argument("name")

    p = sub.add_parser("diff", help="diff two versions (default new = current)")
    p.add_argument("name")
    p.add_argument("old", type=int)
    p.add_argument("new", nargs="?", type=int)

    p = sub.add_parser("rollback", help="restore a version as a new version")
    p.add_argument("name")
    p.add_argument("version", type=int)

    sub.add_parser("drift", help="find entries whose body changed vs checksum")

    p = sub.add_parser("verify", help="verify one entry's checksum")
    p.add_argument("name")

    args = parser.parse_args(argv)

    if args.cmd == "add":
        return cmd_add(args)
    if args.cmd == "list":
        return cmd_list(args)
    if args.cmd == "get":
        return cmd_get(args)
    if args.cmd == "history":
        return cmd_history(args)
    if args.cmd == "diff":
        return cmd_diff(args)
    if args.cmd == "rollback":
        return cmd_rollback(args)
    if args.cmd == "drift":
        return cmd_drift(args)
    if args.cmd == "verify":
        return cmd_verify(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
