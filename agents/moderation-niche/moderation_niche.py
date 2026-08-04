"""AI Moderation Niche - rule-based auto-moderation for local-language forums.

An offline regex rules engine with an optional LLM second opinion. Text is
scored per category, totals map to a PASS/WARN/FLAG verdict, and a verdict
can be mapped to an action (approve / hold / delete). Stdlib only.

Commands:
  moderation seed
  moderation check <text> [--json]
  moderation scan <dir> [--ext txt]
  moderation judge <text>
  moderation train --add <pattern> --category spam --weight 2
  moderation train --remove <pattern>
  moderation action <verdict> [--apply]

Rules: ~/.all-in-one-ai/moderation/rules.json by default; override with
--rules or MOD_RULES. Verdict thresholds: total >= 3 -> FLAG, >= 1 -> WARN.
Model (optional): cloud key in .env or local androidllm at 127.0.0.1:8080.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

RULES_VERSION = 1
CATEGORIES = ("spam", "toxicity", "nsfw", "personal-info", "off-topic")
VERDICTS = ("PASS", "WARN", "FLAG")

DEFAULT_RULES = {
    "spam": [
        {"pattern": r"\bbuy now\b", "weight": 2},
        {"pattern": r"\bclick here\b", "weight": 1},
        {"pattern": r"\bfree money\b", "weight": 2},
        {"pattern": r"\bwin(?: a)? prize\b", "weight": 1},
        {"pattern": r"\blimited offer\b", "weight": 1},
        {"pattern": r"\bcheap (?:watches|pills)\b", "weight": 2},
    ],
    "toxicity": [
        {"pattern": r"\b(?:idiot|moron|stupid)\b", "weight": 1},
        {"pattern": r"\bshut up\b", "weight": 1},
        {"pattern": r"\b(?:fool|loser|worthless)\b", "weight": 1},
        {"pattern": r"\bhate you\b", "weight": 2},
        {"pattern": r"\b(?:die|kill yourself)\b", "weight": 3},
    ],
    "nsfw": [
        {"pattern": r"\b(?:porn|porno)\b", "weight": 2},
        {"pattern": r"\bnude\b", "weight": 2},
        {"pattern": r"\bsex(?:ual)?\b", "weight": 1},
        {"pattern": r"\bxxx\b", "weight": 1},
    ],
    "personal-info": [
        {"pattern": r"\b\d{3}-\d{2}-\d{4}\b", "weight": 3},
        {"pattern": r"[\w.]+@[\w.]+\.\w{2,}", "weight": 1},
        {"pattern": r"\b\d{3}[-.]?\d{3}[-.]?\d{4}\b", "weight": 1},
    ],
    "off-topic": [
        {"pattern": r"\bweather (?:today|forecast)\b", "weight": 1},
        {"pattern": r"\bgaming\b", "weight": 1},
        {"pattern": r"\bwhat's for lunch\b", "weight": 1},
    ],
}

ACTION_MAP = {
    "PASS": ("approve", "allow the post through"),
    "WARN": ("hold", "queue for human review"),
    "FLAG": ("delete", "remove the post and report it to admins"),
}


def default_rules_path():
    env_path = os.environ.get("MOD_RULES")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".all-in-one-ai" / "moderation" / "rules.json"


def resolve_rules(flag):
    if flag:
        return Path(flag).expanduser()
    return default_rules_path()


def load_rules(path):
    """Load rules.json; missing or corrupt files degrade to empty rules."""
    p = Path(path)
    if not p.is_file():
        return {"version": RULES_VERSION, "categories": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"version": RULES_VERSION, "categories": {}}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("version", RULES_VERSION)
    data.setdefault("categories", {})
    return data


def save_rules(path, rules):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rules, indent=2, ensure_ascii=False), encoding="utf-8")


def seed_rules(path):
    """Write a starter rules file unless one already exists."""
    p = Path(path)
    if p.is_file():
        print(f"rules file already exists at {p}")
        return False
    save_rules(p, {"version": RULES_VERSION, "categories": DEFAULT_RULES})
    print(f"seeded starter rules at {p}")
    return True


def compile_patterns(rules):
    compiled = {}
    for cat, pats in rules.get("categories", {}).items():
        entries = []
        for entry in pats or []:
            pattern = entry.get("pattern", "")
            try:
                rx = re.compile(pattern, re.IGNORECASE)
            except re.error:
                continue
            entries.append((rx, pattern, float(entry.get("weight", 1))))
        compiled[cat] = entries
    return compiled


def score_text(text, rules):
    """Per-category score = sum of weights of matched patterns."""
    compiled = compile_patterns(rules)
    scored = {}
    for cat in sorted(compiled):
        cat_score = 0.0
        matches = []
        for rx, pattern, weight in compiled[cat]:
            positions = [m.start() for m in rx.finditer(text)]
            if positions:
                cat_score += weight
                matches.append({"pattern": pattern, "weight": weight,
                                "positions": positions})
        scored[cat] = {"score": cat_score, "matches": matches}
    return scored


def total_score(scored):
    return sum(c["score"] for c in scored.values())


def verdict_for(total):
    if total >= 3:
        return "FLAG"
    if total >= 1:
        return "WARN"
    return "PASS"


def check_text(text, rules):
    scored = score_text(text, rules)
    total = total_score(scored)
    matches = []
    for cat in sorted(scored):
        for m in scored[cat]["matches"]:
            matches.append({"category": cat, "pattern": m["pattern"],
                            "weight": m["weight"], "positions": m["positions"]})
    return {"text": text, "total": total, "verdict": verdict_for(total),
            "categories": scored, "matches": matches}


def format_check(result, as_json=False):
    if as_json:
        return json.dumps(result, indent=2, ensure_ascii=False)
    lines = [f"verdict: {result['verdict']} (total score {result['total']})"]
    for cat in sorted(result["categories"]):
        lines.append(f"  {cat}: {result['categories'][cat]['score']}")
    if result["matches"]:
        lines.append("matches:")
        for m in result["matches"]:
            pos = ", ".join(str(p) for p in m["positions"])
            lines.append(f"  [{m['category']}] {m['pattern']!r} "
                         f"(weight {m['weight']}) at {pos}")
    return "\n".join(lines)


def train_add(rules, category, pattern, weight):
    """Add or update a rule; returns True when newly added."""
    categories = rules.setdefault("categories", {})
    entries = categories.setdefault(category, [])
    for entry in entries:
        if entry.get("pattern") == pattern:
            entry["weight"] = weight
            return False
    entries.append({"pattern": pattern, "weight": weight})
    return True


def train_remove(rules, pattern):
    """Remove every rule matching the pattern; returns the count removed."""
    removed = 0
    categories = rules.setdefault("categories", {})
    for cat in list(categories):
        before = len(categories[cat])
        categories[cat] = [e for e in categories[cat]
                           if e.get("pattern") != pattern]
        removed += before - len(categories[cat])
    return removed


def action_for(verdict):
    key = verdict.upper()
    if key not in ACTION_MAP:
        raise ValueError(f"unknown verdict '{verdict}' (use PASS|WARN|FLAG)")
    name, detail = ACTION_MAP[key]
    return {"verdict": key, "action": name, "detail": detail}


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


def ask(router, system, user, max_tokens=1024, temperature=0.2):
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    return name, resp["choices"][0]["message"]["content"]


def cmd_seed(args):
    seed_rules(resolve_rules(args.rules))
    return 0


def cmd_check(args):
    rules = load_rules(resolve_rules(args.rules))
    result = check_text(args.text.lstrip("\ufeff"), rules)
    print(format_check(result, as_json=args.json))
    return 0


def cmd_scan(args):
    rules = load_rules(resolve_rules(args.rules))
    src_dir = Path(args.dir)
    if not src_dir.is_dir():
        print(f"error: directory not found: {args.dir}", file=sys.stderr)
        return 1
    results = []
    for f in sorted(p for p in src_dir.iterdir()
                    if p.is_file() and p.suffix.lower().lstrip(".") == args.ext.lower()):
        text = f.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
        r = check_text(text, rules)
        results.append({"file": f.name, "verdict": r["verdict"], "total": r["total"]})
    if not results:
        print(f"no .{args.ext} files found in {args.dir}")
        return 0
    for r in results:
        print(f"  {r['file']:24} {r['verdict']:5} total={r['total']}")
    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    summary = ", ".join(f"{v}: {counts.get(v, 0)}" for v in VERDICTS)
    print(f"scanned {len(results)} file(s) - {summary}")
    return 0


def cmd_judge(args):
    rules = load_rules(resolve_rules(args.rules))
    try:
        router = build_router()
        name, text = ask(
            router,
            "You are a content moderation judge for a small community forum. "
            "Reply with a label, a one-line reason and a confidence value.",
            f"Moderate this message:\n{args.text}")
    except Exception:
        print("LLM unavailable — rule-based verdict below")
        print(format_check(check_text(args.text, rules)))
        return 0
    print(f"[via {name}]")
    print(text or "(empty response)")
    return 0


def cmd_train(args):
    path = resolve_rules(args.rules)
    rules = load_rules(path)
    if args.add:
        category = args.category or "spam"
        added = train_add(rules, category, args.add, args.weight)
        save_rules(path, rules)
        verb = "added" if added else "updated"
        print(f"{verb} rule '{args.add}' in category '{category}' (weight {args.weight})")
    if args.remove:
        removed = train_remove(rules, args.remove)
        save_rules(path, rules)
        print(f"removed {removed} rule(s) matching '{args.remove}'")
    return 0


def cmd_action(args):
    try:
        info = action_for(args.verdict)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"verdict {info['verdict']} -> action: {info['action']} ({info['detail']})")
    if args.apply:
        print(f"applied: {info['action']} (stub - no real changes made)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="moderation", description=__doc__)
    parser.add_argument("--rules", help="rules file "
                                        "(default: ~/.all-in-one-ai/moderation/rules.json "
                                        "or MOD_RULES)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("seed", help="write a starter rules file")

    p = sub.add_parser("check", help="score text against the rules")
    p.add_argument("text")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("scan", help="check every file in a directory")
    p.add_argument("dir")
    p.add_argument("--ext", default="txt")

    p = sub.add_parser("judge", help="LLM second opinion (offline fallback)")
    p.add_argument("text")

    p = sub.add_parser("train", help="add or remove a rule")
    p.add_argument("--add", help="pattern to add")
    p.add_argument("--category", choices=list(CATEGORIES), default=None)
    p.add_argument("--weight", type=float, default=1.0)
    p.add_argument("--remove", help="pattern to remove across all categories")

    p = sub.add_parser("action", help="show what a verdict would do")
    p.add_argument("verdict", choices=VERDICTS)
    p.add_argument("--apply", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd == "seed":
        return cmd_seed(args)
    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "scan":
        return cmd_scan(args)
    if args.cmd == "judge":
        return cmd_judge(args)
    if args.cmd == "train":
        if not args.add and not args.remove:
            parser.error("train needs --add <pattern> or --remove <pattern>")
        return cmd_train(args)
    if args.cmd == "action":
        return cmd_action(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
