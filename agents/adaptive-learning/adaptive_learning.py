"""Adaptive Learning - AI tutoring with SM-2 spaced repetition.

Commands:
  new       add a card (box 0, due today)
  review    review due cards and apply SM-2 (score >= 4 passes)
  schedule  due counts, per-box counts, next 7 days workload
  stats     totals and box distribution
  quiz      LLM-generated questions with a built-in KB fallback
  import    batch add cards from a CSV (question,answer)

Store: JSON at ~/.all-in-one-ai/learning/cards.json (override via --store
or CARDS_STORE). Stdlib only and fully offline except for quiz's optional
LLM call, which degrades to the built-in knowledge base on any failure.
"""
import argparse
import csv
import datetime
import json
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

DEFAULT_INTERVALS = (1, 6, 21, 45, 90)
DEFAULT_EASE = 2.5
MIN_EASE = 1.3
MAX_EASE = 2.5


def default_store_path():
    return os.path.join(os.path.expanduser("~"), ".all-in-one-ai", "learning", "cards.json")


def resolve_store(args):
    if getattr(args, "store", None):
        return args.store
    return os.environ.get("CARDS_STORE") or default_store_path()


def today():
    return datetime.date.today().isoformat()


def add_days(iso_date, days):
    d = datetime.date.fromisoformat(iso_date)
    return (d + datetime.timedelta(days=days)).isoformat()


def load_cards(path):
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (ValueError, OSError) as e:
        print(f"warning: corrupt card store ({e}); starting fresh", file=sys.stderr)
        return []
    if not isinstance(data, list):
        return []
    return [c for c in data if isinstance(c, dict)]


def save_cards(path, cards):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cards, f, indent=2)


def new_card(question, answer, ref=None):
    created = ref or today()
    return {
        "id": uuid.uuid4().hex[:8],
        "question": question,
        "answer": answer,
        "box": 0,
        "interval_days": 1,
        "due": created,
        "ease": DEFAULT_EASE,
        "created": created,
    }


def is_due(card, ref=None):
    ref = ref or today()
    return card.get("due", "1970-01-01") <= ref


def apply_sm2(card, score):
    score = int(score)
    if score >= 4:
        new_box = int(card.get("box", 0)) + 1
        if new_box < len(DEFAULT_INTERVALS):
            interval = DEFAULT_INTERVALS[new_box]
        else:
            interval = round(float(card.get("interval_days", 1)) *
                             float(card.get("ease", DEFAULT_EASE)))
        if interval < 1:
            interval = 1
        ease = float(card.get("ease", DEFAULT_EASE))
        ease += 0.1 - (5 - score) * (0.08 + (5 - score) * 0.02)
        ease = max(MIN_EASE, min(MAX_EASE, ease))
        card["box"] = new_box
        card["interval_days"] = interval
        card["ease"] = round(ease, 3)
        card["due"] = add_days(today(), interval)
    else:
        card["box"] = 0
        card["interval_days"] = 1
        card["due"] = add_days(today(), 1)
    return card


def review(store_path, limit=None, score=None, ref=None):
    cards = load_cards(store_path)
    due = [c for c in cards if is_due(c, ref)]
    due.sort(key=lambda c: c.get("due", ""))
    if limit:
        due = due[:limit]
    if score is not None:
        for c in due:
            apply_sm2(c, score)
    else:
        for c in due:
            print(f"Q: {c['question']}")
            input("press enter to reveal answer")
            print(f"A: {c['answer']}")
            raw = input("score 0-5: ")
            try:
                s = int(raw.strip())
            except ValueError:
                s = 3
            apply_sm2(c, s)
    save_cards(store_path, cards)
    return due


def schedule(store_path, ref=None, days=7):
    cards = load_cards(store_path)
    ref = ref or today()
    due_today = sum(1 for c in cards if is_due(c, ref))
    boxes = {}
    for c in cards:
        b = int(c.get("box", 0))
        boxes[b] = boxes.get(b, 0) + 1
    next_days = []
    for offset in range(days):
        d = add_days(ref, offset)
        n = sum(1 for c in cards if c.get("due", "") == d)
        next_days.append({"date": d, "count": n})
    return {"total": len(cards), "due_today": due_today, "boxes": boxes,
            "next_days": next_days}


def stats(store_path):
    cards = load_cards(store_path)
    total = len(cards)
    avg_ease = round(sum(float(c.get("ease", DEFAULT_EASE)) for c in cards) / total, 3) if total else 0.0
    boxes = {}
    for c in cards:
        b = int(c.get("box", 0))
        boxes[b] = boxes.get(b, 0) + 1
    return {"total": total, "avg_ease": avg_ease, "boxes": boxes}


def import_csv(store_path, csv_path):
    cards = load_cards(store_path)
    added = 0
    with open(csv_path, newline="", encoding="utf-8") as f:
        for row in csv.reader(f):
            if not row or not any(cell.strip() for cell in row):
                continue
            q = (row[0] if len(row) > 0 else "").strip()
            a = (row[1] if len(row) > 1 else "").strip()
            if q.lower() == "question" and a.lower() == "answer":
                continue
            if not q:
                continue
            cards.append(new_card(q, a))
            added += 1
    save_cards(store_path, cards)
    return added


KNOWLEDGE_BASE = {
    "python": [
        ("What is a list comprehension?",
         "A concise way to build lists, e.g. [x * 2 for x in range(10)]."),
        ("What is the GIL?",
         "The Global Interpreter Lock: a mutex that lets only one thread run "
         "Python bytecode at a time."),
        ("What is a decorator?",
         "A function that takes a function and returns a wrapped version, "
         "applied with @syntax."),
        ("What does `is` compare?",
         "Identity (same object), while == compares value."),
        ("What is a generator?",
         "A function using yield that produces values lazily, one at a time."),
    ],
    "rust": [
        ("What does ownership mean?",
         "Each value has exactly one owner; when the owner goes out of scope "
         "the value is dropped."),
        ("What is borrowing?",
         "Using a reference &T or &mut T without taking ownership, governed "
         "by the borrow checker."),
        ("What is a lifetime?",
         "A static analysis label ensuring references do not outlive the "
         "data they point to."),
        ("What is Result<T, E>?",
         "The error-handling enum: Ok(T) for success or Err(E) for failure, "
         "usually with ?."),
        ("What is cargo?",
         "Rust's build system and package manager, run via `cargo build`, "
         "`cargo test`, `cargo run`."),
    ],
    "sql": [
        ("What does a JOIN do?",
         "Combines rows from two tables based on a related column."),
        ("What is an index?",
         "A data structure that speeds up lookups on a column at the cost of "
         "slower writes and extra storage."),
        ("What is a primary key?",
         "A column or columns that uniquely identify each row in a table."),
        ("What does GROUP BY do?",
         "Groups rows that share a value so aggregate functions like COUNT, "
         "SUM, AVG can run per group."),
        ("What is normalization?",
         "Organizing schema to reduce redundancy and avoid update anomalies."),
    ],
}


def quiz_from_kb(subject, count):
    items = KNOWLEDGE_BASE.get(subject.strip().lower())
    if not items:
        return []
    return items[:count]


def quiz_from_llm(router, subject, count):
    name, content = ask(router, [
        {"role": "system", "content": "You are a tutoring quiz writer. Return "
                                      "a JSON array of question/answer objects "
                                      "with keys \"q\" and \"a\", no prose."},
        {"role": "user", "content": f"Write {count} practice questions about {subject}."},
    ])
    raw = (content or "[]").strip()
    raw = raw.replace("```json", "").replace("```", "")
    data = json.loads(raw)
    return [(str(item.get("q", "")), str(item.get("a", ""))) for item in data if item.get("q")]


def quiz(subject, count=5, router=None):
    if router is not None:
        try:
            qas = quiz_from_llm(router, subject, count)
            if qas:
                return qas
        except Exception:
            pass
    return quiz_from_kb(subject, count)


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
        print("[adaptive-learning] no cloud key found in .env - using local androidllm only",
              file=sys.stderr)
    return Router(providers)


def ask(router, messages, max_tokens=1024, temperature=0.3):
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    text = resp["choices"][0]["message"]["content"] if isinstance(resp, dict) else None
    return name, text


def cmd_new(args):
    store = resolve_store(args)
    cards = load_cards(store)
    card = new_card(args.q, args.a)
    cards.append(card)
    save_cards(store, cards)
    print(f"added card {card['id']} (box 0, due {card['due']})")
    return 0


def cmd_review(args):
    store = resolve_store(args)
    due = review(store, limit=args.limit, score=args.score)
    for c in due:
        print(f"Q: {c['question']}")
        print(f"A: {c['answer']}")
        print(f"  box={c['box']} interval={c['interval_days']}d ease={c['ease']} due={c['due']}")
    print(f"{len(due)} card(s) reviewed")
    return 0


def cmd_schedule(args):
    sched = schedule(resolve_store(args))
    if args.json:
        print(json.dumps(sched, indent=2))
    else:
        print(f"total: {sched['total']}  due today: {sched['due_today']}")
        print("boxes: " + ", ".join(f"box {b}: {n}" for b, n in sorted(sched["boxes"].items())))
        for d in sched["next_days"]:
            print(f"  {d['date']}: {d['count']} card(s)")
    return 0


def cmd_stats(args):
    s = stats(resolve_store(args))
    print(f"total: {s['total']}")
    print(f"avg ease: {s['avg_ease']}")
    print("boxes: " + ", ".join(f"box {b}: {n}" for b, n in sorted(s["boxes"].items())))
    return 0


def cmd_quiz(args):
    try:
        router = build_router()
    except Exception:
        router = None
    qas = quiz(args.subject, count=args.count, router=router)
    if not qas:
        print(f"no questions available for subject '{args.subject}' "
              "(try python, rust, or sql)")
        return 1
    for i, (q, a) in enumerate(qas, 1):
        print(f"{i}. Q: {q}")
        print(f"   A: {a}")
    return 0


def cmd_import(args):
    store = resolve_store(args)
    added = import_csv(store, args.file)
    print(f"imported {added} card(s) from {args.file}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="adaptive-learning", description=__doc__)
    parser.add_argument("--store", default=None, help="path to the card store")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("new", help="add a card")
    p.add_argument("--q", required=True)
    p.add_argument("--a", required=True)
    p.add_argument("--store", default=None, help="path to the card store")

    p = sub.add_parser("review", help="review due cards with SM-2")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--score", type=int, default=None, help="non-interactive score 0-5")
    p.add_argument("--store", default=None, help="path to the card store")

    p = sub.add_parser("schedule", help="due counts and next 7 days")
    p.add_argument("--json", action="store_true")
    p.add_argument("--store", default=None, help="path to the card store")

    p = sub.add_parser("stats", help="totals and box distribution")
    p.add_argument("--store", default=None, help="path to the card store")

    p = sub.add_parser("quiz", help="practice questions (LLM + KB fallback)")
    p.add_argument("--subject", default="python")
    p.add_argument("--count", type=int, default=5)
    p.add_argument("--store", default=None, help="path to the card store")

    p = sub.add_parser("import", help="batch add cards from a CSV")
    p.add_argument("file")
    p.add_argument("--store", default=None, help="path to the card store")

    args = parser.parse_args(argv)

    if args.cmd == "new":
        return cmd_new(args)
    if args.cmd == "review":
        return cmd_review(args)
    if args.cmd == "schedule":
        return cmd_schedule(args)
    if args.cmd == "stats":
        return cmd_stats(args)
    if args.cmd == "quiz":
        return cmd_quiz(args)
    if args.cmd == "import":
        return cmd_import(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
