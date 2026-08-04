"""Agent Marketplace - CLI registry for "Agent Cards".

Agent Cards are JSON manifests describing AI agents (name, description,
category, tags, commands, version, author, repo). The registry is a single
JSON index on disk; it works fully offline.

Registry location (first match wins):
  --registry PATH, then AGENT_REGISTRY, then ~/.all-in-one-ai/marketplace

Commands:
  marketplace init [--registry PATH]
  marketplace add <card.json>
  marketplace list [--category C] [--tag t] [--json]
  marketplace show <name>
  marketplace search <query>
  marketplace remove <name>
  marketplace validate <card.json>
"""
import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

VERSION_RE = re.compile(r"^\d+\.\d+(\.\d+)?$")
INDEX_VERSION = 1
REQUIRED_FIELDS = ("name", "description", "version")


def default_registry():
    """Default registry directory from AGENT_REGISTRY or the home folder."""
    env_path = os.environ.get("AGENT_REGISTRY")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".all-in-one-ai" / "marketplace"


def resolve_registry(flag):
    """Resolve the registry path: flag, then env, then default."""
    if flag:
        return Path(flag).expanduser()
    return default_registry()


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def validate_card(card):
    """Return a list of validation errors; an empty list means valid."""
    errors = []
    if not isinstance(card, dict):
        return ["card must be a JSON object"]
    for field in REQUIRED_FIELDS:
        value = card.get(field)
        if not value or not isinstance(value, str):
            errors.append(f"missing required string field: {field}")
    version = card.get("version")
    if isinstance(version, str) and not VERSION_RE.fullmatch(version):
        errors.append(f"invalid version '{version}' (expects MAJOR.MINOR or MAJOR.MINOR.PATCH)")
    return errors


def load_registry(path):
    """Load the registry index; missing or corrupt files degrade to empty."""
    p = Path(path) / "index.json"
    if not p.is_file():
        return {"version": INDEX_VERSION, "cards": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"version": INDEX_VERSION, "cards": {}}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("version", INDEX_VERSION)
    data.setdefault("cards", {})
    return data


def save_registry(path, data):
    p = Path(path) / "index.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def search_cards(cards, query):
    """Case-insensitive substring search across all card text fields."""
    q = query.lower()
    out = []
    for card in cards:
        hay = " ".join([
            str(card.get("name", "")),
            str(card.get("description", "")),
            str(card.get("category", "")),
            str(card.get("author", "")),
            str(card.get("repo", "")),
            " ".join(card.get("tags") or []),
            " ".join(card.get("commands") or []),
        ]).lower()
        if q in hay:
            out.append(card)
    return out


def cmd_init(args):
    path = resolve_registry(args.registry)
    save_registry(path, load_registry(path))
    print(f"registry ready at {path}")
    return 0


def cmd_add(args):
    path = resolve_registry(args.registry)
    try:
        card = json.loads(Path(args.card).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"cannot read card: {e}")
        return 1
    errors = validate_card(card)
    if errors:
        for err in errors:
            print(f"error: {err}")
        return 1
    name = card["name"]
    data = load_registry(path)
    if name in data["cards"]:
        print(f"error: card '{name}' already exists")
        return 1
    card = dict(card)
    card["stored_at"] = now_iso()
    data["cards"][name] = card
    save_registry(path, data)
    print(f"added '{name}' v{card['version']} to {path}")
    return 0


def cmd_list(args):
    path = resolve_registry(args.registry)
    data = load_registry(path)
    cards = list(data["cards"].values())
    category = getattr(args, "category", None)
    tag = getattr(args, "tag", None)
    if category:
        cards = [c for c in cards if c.get("category") == category]
    if tag:
        cards = [c for c in cards
                 if tag.lower() in [t.lower() for t in (c.get("tags") or [])]]
    cards.sort(key=lambda c: c["name"])
    if getattr(args, "json", False):
        print(json.dumps(cards, indent=2, ensure_ascii=False))
        return 0
    if not cards:
        print("(no cards)")
        return 0
    for c in cards:
        tags = ", ".join(c.get("tags") or []) or "-"
        print(f"{c['name']:24} v{c['version']:8} [{tags}] {c.get('description', '')[:60]}")
    return 0


def cmd_show(args):
    path = resolve_registry(args.registry)
    data = load_registry(path)
    card = data["cards"].get(args.name)
    if card is None:
        print(f"not found: {args.name}")
        return 1
    print(json.dumps(card, indent=2, ensure_ascii=False))
    return 0


def cmd_search(args):
    path = resolve_registry(args.registry)
    data = load_registry(path)
    results = search_cards(list(data["cards"].values()), args.query)
    if not results:
        print("no matches")
        return 0
    for c in sorted(results, key=lambda c: c["name"]):
        print(f"{c['name']:24} v{c['version']:8}  {c.get('description', '')[:60]}")
    return 0


def cmd_remove(args):
    path = resolve_registry(args.registry)
    data = load_registry(path)
    if args.name not in data["cards"]:
        print(f"not found: {args.name}")
        return 1
    del data["cards"][args.name]
    save_registry(path, data)
    print(f"removed '{args.name}'")
    return 0


def cmd_validate(args):
    try:
        card = json.loads(Path(args.card).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"cannot read card: {e}")
        return 1
    errors = validate_card(card)
    if errors:
        for err in errors:
            print(f"error: {err}")
        return 1
    print(f"valid card '{card['name']}' v{card['version']}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="marketplace", description=__doc__)
    parser.add_argument("--registry", help="registry directory "
                        "(default: ~/.all-in-one-ai/marketplace or AGENT_REGISTRY)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create the registry")

    p = sub.add_parser("add", help="add a card from a JSON manifest")
    p.add_argument("card")

    p = sub.add_parser("list", help="list cards")
    p.add_argument("--category", help="filter by category")
    p.add_argument("--tag", help="filter by tag")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("show", help="show one card")
    p.add_argument("name")

    p = sub.add_parser("search", help="search cards")
    p.add_argument("query")

    p = sub.add_parser("remove", help="remove a card")
    p.add_argument("name")

    p = sub.add_parser("validate", help="validate a card manifest without adding it")
    p.add_argument("card")

    args = parser.parse_args(argv)

    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "add":
        return cmd_add(args)
    if args.cmd == "list":
        return cmd_list(args)
    if args.cmd == "show":
        return cmd_show(args)
    if args.cmd == "search":
        return cmd_search(args)
    if args.cmd == "remove":
        return cmd_remove(args)
    if args.cmd == "validate":
        return cmd_validate(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
