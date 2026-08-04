"""AI Memory Layer - persistent cross-session memory for coding agents.

A tiny file-based key/value store with tags, versioning and pruning. Lives at
~/.all-in-one-ai-mem/memory.json by default; override with the --store flag
or the MEMORY_STORE env var. An optional LLM digest can be written next to
the store with `summarize`.

Commands:
  memory add [--tags a,b] <key> <value>
  memory get <key>
  memory search <query> [--tag t]
  memory list [--json]
  memory forget <key>
  memory prune --older-than 30d
  memory summarize
  memory export --format json|markdown

Model (optional): cloud key in .env or local androidllm at 127.0.0.1:8080.
"""
import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

STORE_VERSION = 1


def default_store_path():
    env_path = os.environ.get("MEMORY_STORE")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".all-in-one-ai-mem" / "memory.json"


def resolve_store(flag):
    if flag:
        return Path(flag).expanduser()
    return default_store_path()


def load_store(path):
    """Load the store; missing or corrupt files degrade to an empty store."""
    p = Path(path)
    if not p.is_file():
        return {"version": STORE_VERSION, "memories": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"version": STORE_VERSION, "memories": {}}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("version", STORE_VERSION)
    data.setdefault("memories", {})
    return data


def save_store(path, store):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def add(store, key, value, tags=None):
    """Upsert a memory; existing keys keep created_at and bump version."""
    now = now_iso()
    rec = store["memories"].get(key)
    if rec is None:
        rec = {"key": key, "value": value, "tags": list(tags or []),
               "created_at": now, "updated_at": now, "version": 1}
        store["memories"][key] = rec
    else:
        rec["value"] = value
        if tags is not None:
            rec["tags"] = list(tags)
        rec["updated_at"] = now
        rec["version"] = rec.get("version", 0) + 1
    return rec


def get(store, key):
    return store["memories"].get(key)


def search(store, query, tag=None):
    """Case-insensitive substring match on key and value, optional tag filter."""
    q = query.lower()
    out = []
    for rec in store["memories"].values():
        if q not in rec["value"].lower() and q not in rec["key"].lower():
            continue
        if tag:
            names = [t.lower() for t in rec.get("tags", [])]
            if tag.lower() not in names:
                continue
        out.append(rec)
    return out


def forget(store, key):
    return store["memories"].pop(key, None)


def parse_age(s):
    """Parse '30d' / '12h' / '45m' into seconds; raises ValueError otherwise."""
    m = re.fullmatch(r"(\d+)\s*([dhm])", s.strip().lower())
    if not m:
        raise ValueError(f"invalid age '{s}' (use e.g. 30d, 12h, 30m)")
    n, unit = int(m.group(1)), m.group(2)
    mult = {"d": 86400, "h": 3600, "m": 60}[unit]
    return n * mult


def prune(store, age_secs, now=None):
    """Drop memories whose updated_at is older than age_secs; returns removed keys."""
    ts = (now if now is not None
          else datetime.datetime.now(datetime.timezone.utc).timestamp())
    cutoff = ts - age_secs
    removed = []
    for key, rec in list(store["memories"].items()):
        try:
            t = datetime.datetime.fromisoformat(rec["updated_at"]).timestamp()
        except (KeyError, ValueError, TypeError):
            t = 0.0
        if t < cutoff:
            removed.append(key)
            del store["memories"][key]
    return removed


def export_json(store):
    return {"version": store.get("version", STORE_VERSION),
            "memories": store.get("memories", {})}


def export_markdown(store):
    lines = ["# AI Memory Layer", ""]
    for key in sorted(store["memories"]):
        rec = store["memories"][key]
        lines.append(f"## {rec['key']}")
        lines.append(f"- version: {rec.get('version', 1)}")
        lines.append(f"- updated_at: {rec.get('updated_at', '')}")
        lines.append(f"- tags: {', '.join(rec.get('tags', [])) or '-'}")
        lines.append("")
        lines.append(rec.get("value", ""))
        lines.append("")
    return "\n".join(lines)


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
        print("[memory] no cloud key found in .env - using local androidllm only", file=sys.stderr)
    return Router(providers)


def ask(router, system, user, max_tokens=1024, temperature=0.7):
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    return name, resp["choices"][0]["message"]["content"]


def cmd_add(args):
    store_path = resolve_store(args.store)
    store = load_store(store_path)
    tags = args.tags.split(",") if args.tags else None
    rec = add(store, args.key, args.value, tags=tags)
    save_store(store_path, store)
    print(f"stored '{args.key}' (version {rec['version']}) at {store_path}")
    return 0


def cmd_get(args):
    store = load_store(resolve_store(args.store))
    rec = get(store, args.key)
    if rec is None:
        print(f"not found: {args.key}")
        return 1
    print(rec["value"])
    print(f"key: {rec['key']}")
    print(f"version: {rec.get('version', 1)}")
    print(f"tags: {', '.join(rec.get('tags', [])) or '-'}")
    print(f"created_at: {rec.get('created_at', '')}")
    print(f"updated_at: {rec.get('updated_at', '')}")
    return 0


def cmd_search(args):
    store = load_store(resolve_store(args.store))
    results = search(store, args.query, tag=args.tag)
    if not results:
        print("no matches")
        return 0
    for rec in results:
        tags = ", ".join(rec.get("tags", [])) or "-"
        print(f"{rec['key']}  [{tags}]  v{rec.get('version', 1)}: {rec['value']}")
    return 0


def cmd_list(args):
    store = load_store(resolve_store(args.store))
    if args.json:
        print(json.dumps(export_json(store), indent=2))
        return 0
    if not store["memories"]:
        print("(empty store)")
        return 0
    for key in sorted(store["memories"]):
        rec = store["memories"][key]
        tags = ", ".join(rec.get("tags", [])) or "-"
        print(f"{key}  [{tags}]  v{rec.get('version', 1)}  {rec.get('updated_at', '')}")
    return 0


def cmd_forget(args):
    store_path = resolve_store(args.store)
    store = load_store(store_path)
    rec = forget(store, args.key)
    if rec is None:
        print(f"not found: {args.key}")
        return 1
    save_store(store_path, store)
    print(f"forgot '{args.key}'")
    return 0


def cmd_prune(args):
    store_path = resolve_store(args.store)
    store = load_store(store_path)
    try:
        age_secs = parse_age(args.older_than)
    except ValueError as e:
        print(e)
        return 1
    removed = prune(store, age_secs)
    if removed:
        save_store(store_path, store)
    print(f"removed {len(removed)} memory/memories older than {args.older_than}"
          + (f": {', '.join(removed)}" if removed else ""))
    return 0


def cmd_summarize(args):
    store_path = resolve_store(args.store)
    store = load_store(store_path)
    if not store["memories"]:
        print("store is empty - nothing to summarize")
        return 0
    digest = "\n".join(f"- {k}: {rec['value'][:200]}" for k, rec in store["memories"].items())
    try:
        router = build_router()
        name, text = ask(
            router,
            "You are an AI memory curator. Distill the memories below into a concise "
            "cross-session digest that a coding agent can reload next session.",
            f"Current memories:\n{digest}",
            max_tokens=args.max_tokens)
    except Exception as e:
        print(f"LLM unavailable: {e} - no summary written")
        return 1
    out = store_path.parent / (store_path.stem + ".summary.md")
    out.write_text(f"# Memory summary\n\n(compiled {now_iso()} via {name})\n\n{text}",
                   encoding="utf-8")
    print(f"summary written to {out}")
    return 0


def cmd_export(args):
    store = load_store(resolve_store(args.store))
    if args.format == "json":
        print(json.dumps(export_json(store), indent=2))
    else:
        print(export_markdown(store))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="memory", description=__doc__)
    parser.add_argument("--store", help="path to the memory store "
                                        "(default: ~/.all-in-one-ai-mem/memory.json or MEMORY_STORE)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add", help="add or update a memory")
    p.add_argument("--tags", help="comma-separated tags, e.g. a,b")
    p.add_argument("key")
    p.add_argument("value")

    p = sub.add_parser("get", help="read a memory with metadata")
    p.add_argument("key")

    p = sub.add_parser("search", help="case-insensitive substring search")
    p.add_argument("query")
    p.add_argument("--tag", help="only memories with this tag")

    p = sub.add_parser("list", help="list all memories")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("forget", help="delete a memory")
    p.add_argument("key")

    p = sub.add_parser("prune", help="remove memories older than an age")
    p.add_argument("--older-than", required=True, help="e.g. 30d, 12h, 30m")

    p = sub.add_parser("summarize", help="LLM digest of all memories (optional)")
    p.add_argument("--max-tokens", type=int, default=1024)

    p = sub.add_parser("export", help="export the store")
    p.add_argument("--format", choices=("json", "markdown"), default="markdown")

    args = parser.parse_args(argv)

    if args.cmd == "add":
        return cmd_add(args)
    if args.cmd == "get":
        return cmd_get(args)
    if args.cmd == "search":
        return cmd_search(args)
    if args.cmd == "list":
        return cmd_list(args)
    if args.cmd == "forget":
        return cmd_forget(args)
    if args.cmd == "prune":
        return cmd_prune(args)
    if args.cmd == "summarize":
        return cmd_summarize(args)
    if args.cmd == "export":
        return cmd_export(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
