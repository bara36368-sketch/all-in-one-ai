"""Personal AI Agent - a cross-tool read layer for email, notes and calendar.

Aggregates files from any tool into one searchable local inbox and produces
LLM digests. Purely local, stdlib only; the LLM is an optional extra.

Commands:
  personal add <file> --kind note|mail|calendar
  personal scan <dir> --kind note
  personal search <query> [--k 5]
  personal digest [--since 24h]
  personal today
  personal stats

Store: ~/.all-in-one-ai/inbox/ by default; override with --store or
INBOX_STORE. Subfolders: notes/, mail/, calendar/, digests/.
Model (optional): cloud key in .env or local androidllm at 127.0.0.1:8080.
"""
import argparse
import datetime
import json
import math
import os
import re
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

KINDS = ("note", "mail", "calendar")
SUB_FOLDER = {"note": "notes", "mail": "mail", "calendar": "calendar"}
INDEX_VERSION = 1


def default_store():
    env_path = os.environ.get("INBOX_STORE")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".all-in-one-ai" / "inbox"


def resolve_store(flag):
    if flag:
        return Path(flag).expanduser()
    return default_store()


def ensure_store(store):
    """Create the inbox subfolders (notes, mail, calendar, digests)."""
    for sub in SUB_FOLDER.values():
        (Path(store) / sub).mkdir(parents=True, exist_ok=True)
    (Path(store) / "digests").mkdir(parents=True, exist_ok=True)


def tokenize(text):
    """Lowercase tokens with punctuation stripped."""
    return Counter(re.findall(r"[a-z0-9]+", text.lower()))


def load_index(store):
    """Load index.json; missing or corrupt files degrade to an empty index."""
    p = Path(store) / "index.json"
    if not p.is_file():
        return {"version": INDEX_VERSION, "items": [], "df": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"version": INDEX_VERSION, "items": [], "df": {}}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("version", INDEX_VERSION)
    data.setdefault("items", [])
    data.setdefault("df", {})
    return data


def save_index(store, index):
    ensure_store(store)
    p = Path(store) / "index.json"
    p.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")


def rebuild_df(index):
    """Recompute document frequencies from the item term counts."""
    df = {}
    for item in index.get("items", []):
        for term in item.get("terms", {}):
            df[term] = df.get(term, 0) + 1
    index["df"] = df


def unique_target(sub, name):
    base = Path(name)
    cand = sub / base.name
    if not cand.exists():
        return cand
    stem, ext = base.stem, base.suffix
    for i in range(1, 10000):
        cand = sub / f"{stem}-{i}{ext}"
        if not cand.exists():
            return cand
    return sub / f"{stem}-{int(time.time())}{ext}"


def add_file(store, src, kind):
    """Copy a file into the right inbox subfolder and index it."""
    src = Path(src)
    if not src.is_file():
        raise FileNotFoundError(str(src))
    if kind not in KINDS:
        raise ValueError(f"unknown kind '{kind}' (use note|mail|calendar)")
    ensure_store(store)
    sub = Path(store) / SUB_FOLDER[kind]
    target = unique_target(sub, src.name)
    shutil.copy2(src, target)
    text = src.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    item = {
        "id": f"{kind}/{target.name}",
        "kind": kind,
        "name": target.name,
        "rel": str(target.relative_to(Path(store))),
        "mtime": os.path.getmtime(target),
        "size": target.stat().st_size,
        "terms": dict(tokenize(text)),
        "text": text,
    }
    index = load_index(store)
    index["items"] = [i for i in index["items"] if i["id"] != item["id"]]
    index["items"].append(item)
    rebuild_df(index)
    save_index(store, index)
    return item


def scan_dir(store, src_dir, kind):
    """Import every file from a directory, returning the added items."""
    src_dir = Path(src_dir)
    if not src_dir.is_dir():
        raise FileNotFoundError(str(src_dir))
    added = []
    for f in sorted(p for p in src_dir.iterdir() if p.is_file()):
        added.append(add_file(store, f, kind))
    return added


def idf(term, df, n):
    return math.log((n + 1) / (df.get(term, 0) + 1)) + 1.0


def search_index(store, query, k=5):
    """Rank items by tf-idf against the query terms."""
    index = load_index(store)
    items = index.get("items", [])
    n = len(items)
    df = index.get("df", {})
    qterms = tokenize(query)
    scored = []
    for item in items:
        terms = item.get("terms", {})
        score = 0.0
        for qt, qc in qterms.items():
            tf = terms.get(qt, 0)
            if tf:
                score += tf * qc * idf(qt, df, n)
        if score > 0:
            item["_score"] = score
            scored.append(item)
    scored.sort(key=lambda it: it.get("_score", 0.0), reverse=True)
    return scored[:k]


def snippet(text, n=120):
    t = " ".join(text.split())
    return t[:n] + ("..." if len(t) > n else "")


def today_items(store):
    index = load_index(store)
    today = datetime.date.today()
    out = []
    for item in index.get("items", []):
        try:
            d = datetime.date.fromtimestamp(item.get("mtime", 0))
        except (OSError, ValueError, OverflowError):
            continue
        if d == today:
            out.append(item)
    return out


def recent_items(store, since_secs, now=None):
    index = load_index(store)
    if now is None:
        now = time.time()
    cutoff = now - since_secs
    return [item for item in index.get("items", []) if item.get("mtime", 0) >= cutoff]


def parse_age(s):
    """Parse '24h' / '7d' / '30m' into seconds; raises ValueError otherwise."""
    m = re.fullmatch(r"(\d+)\s*([dhm])", s.strip().lower())
    if not m:
        raise ValueError(f"invalid age '{s}' (use e.g. 24h, 7d, 30m)")
    n, unit = int(m.group(1)), m.group(2)
    mult = {"d": 86400, "h": 3600, "m": 60}[unit]
    return n * mult


def offline_summary(items):
    """Group items by kind into a plain-text offline digest."""
    by_kind = {}
    for item in items:
        by_kind.setdefault(item.get("kind", "note"), []).append(item)
    lines = ["# Offline digest", ""]
    for kind in KINDS:
        group = by_kind.get(kind, [])
        if not group:
            continue
        lines.append(f"## {kind} ({len(group)})")
        for item in sorted(group, key=lambda it: it.get("mtime", 0), reverse=True):
            lines.append(f"- {item.get('name', '?')}: {snippet(item.get('text', ''), 80)}")
        lines.append("")
    return "\n".join(lines)


def stats(store):
    index = load_index(store)
    counts = {}
    for item in index.get("items", []):
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    p = Path(store) / "index.json"
    size = p.stat().st_size if p.is_file() else 0
    return {"counts": counts, "total": len(index.get("items", [])), "size": size}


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
    return Router(providers)


def ask(router, system, user, max_tokens=1024, temperature=0.3):
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    return name, resp["choices"][0]["message"]["content"]


def cmd_add(args):
    store = resolve_store(args.store)
    try:
        item = add_file(store, args.file, args.kind)
    except FileNotFoundError as e:
        print(f"error: file not found: {e}", file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"added {item['kind']} -> {Path(store) / item['rel']} ({item['size']} bytes)")
    return 0


def cmd_scan(args):
    store = resolve_store(args.store)
    try:
        items = scan_dir(store, args.dir, args.kind)
    except FileNotFoundError as e:
        print(f"error: directory not found: {e}", file=sys.stderr)
        return 1
    print(f"imported {len(items)} file(s) as {args.kind}")
    return 0


def cmd_search(args):
    store = resolve_store(args.store)
    results = search_index(store, args.query, k=args.k)
    if not results:
        print("no matches")
        return 0
    for item in results:
        print(f"[{item['kind']}] {item['rel']}  score={item.get('_score', 0.0):.3f}")
        print(f"  {snippet(item.get('text', ''))}")
    return 0


def cmd_digest(args):
    store = resolve_store(args.store)
    try:
        since_secs = parse_age(args.since)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    items = recent_items(store, since_secs)
    if not items:
        print("no recent items to digest")
        return 0
    digest = "\n".join(
        f"- [{it.get('kind')}] {it.get('rel')}: {snippet(it.get('text', ''), 200)}"
        for it in items)
    try:
        router = build_router()
        name, text = ask(
            router,
            "You are a personal assistant. Summarize the recent inbox items "
            "below as a short, scannable digest grouped by kind.",
            f"Recent items:\n{digest}",
            max_tokens=1024)
    except Exception:
        print("LLM unavailable - offline digest below", file=sys.stderr)
        print(offline_summary(items))
        return 0
    day = datetime.date.today().isoformat()
    out = Path(store) / "digests" / f"{day}.md"
    ensure_store(store)
    out.write_text(f"# Digest {day}\n\n(compiled via {name})\n\n{text}\n", encoding="utf-8")
    print(f"digest written to {out}")
    return 0


def cmd_today(args):
    store = resolve_store(args.store)
    items = today_items(store)
    if not items:
        print("nothing dated today")
        return 0
    by_kind = {}
    for item in items:
        by_kind.setdefault(item["kind"], []).append(item)
    for kind in KINDS:
        group = by_kind.get(kind, [])
        if not group:
            continue
        print(f"{kind} ({len(group)})")
        for item in sorted(group, key=lambda it: it.get("mtime", 0), reverse=True):
            print(f"  {item['rel']}: {snippet(item.get('text', ''), 80)}")
    return 0


def cmd_stats(args):
    store = resolve_store(args.store)
    s = stats(store)
    print(f"total items: {s['total']}")
    for kind in KINDS:
        print(f"  {kind}: {s['counts'].get(kind, 0)}")
    print(f"index size: {s['size']} bytes")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="personal", description=__doc__)
    parser.add_argument("--store", help="inbox root "
                                        "(default: ~/.all-in-one-ai/inbox or INBOX_STORE)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add", help="import a file into the inbox")
    p.add_argument("file")
    p.add_argument("--kind", choices=KINDS, required=True)

    p = sub.add_parser("scan", help="import every file from a directory")
    p.add_argument("dir")
    p.add_argument("--kind", choices=KINDS, required=True)

    p = sub.add_parser("search", help="tf-idf search over the inbox")
    p.add_argument("query")
    p.add_argument("--k", type=int, default=5, help="top-k results")

    p = sub.add_parser("digest", help="LLM digest of recent items (offline fallback)")
    p.add_argument("--since", default="24h", help="e.g. 24h, 7d, 30m")

    p = sub.add_parser("today", help="items modified today, grouped by kind")

    p = sub.add_parser("stats", help="item counts by kind")

    args = parser.parse_args(argv)

    dispatch = {
        "add": cmd_add,
        "scan": cmd_scan,
        "search": cmd_search,
        "digest": cmd_digest,
        "today": cmd_today,
        "stats": cmd_stats,
    }
    if args.cmd in dispatch:
        return dispatch[args.cmd](args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
