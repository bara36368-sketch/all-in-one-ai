"""Borrow Tutor - explain Rust borrow-checker errors and propose fixes.

Two modes:
  - offline knowledge base for the most common errors (works with no model)
  - LLM explanation for anything else (cloud key or local androidllm)

Commands:
  borrow tutor <error-text>         explain + fixes (offline KB first, LLM fallback)
  borrow explain <file.rs>          run `cargo check` and explain every error
  borrow kb                          list known error codes in the offline KB

Model (optional): cloud key in .env or local androidllm at 127.0.0.1:8080.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

# Offline knowledge base: Rust error codes -> plain explanation + fixes.
# These are the errors every Rust learner hits; no model needed.
KNOWLEDGE_BASE = {
    "E0382": {
        "title": "use of moved value",
        "why": "The value was moved into another owner. Rust has a single owner per "
               "value; after a move you can no longer use the original binding.",
        "fixes": [
            "Borrow instead of moving: `fn f(&self)` / `&s` / `s.as_ref()`.",
            "Clone when you genuinely need two owned copies: `s.clone()`.",
            "Change the type to `Option<T>` or `Arc<T>` so ownership can be shared.",
            "Re-order code: do all reads of the value before it is moved.",
        ],
    },
    "E0502": {
        "title": "cannot borrow as mutable because it is also borrowed as immutable",
        "why": "Rust forbids a mutable borrow while an immutable borrow is alive, to "
               "prevent aliasing a value you are about to change.",
        "fixes": [
            "Restrict the immutable borrow to a smaller scope (block or early copy).",
            "Read the immutable data into a local copy first, then mutate.",
            "Use `RefCell<T>` / `Cell<T>` when the borrow pattern is genuinely runtime-only.",
            "Index by value (`arr[i]` -> `let v = arr[i];`) so no borrow survives.",
        ],
    },
    "E0499": {
        "title": "cannot borrow as mutable more than once at a time",
        "why": "Only one mutable reference to a value may exist at a time.",
        "fixes": [
            "Scope each mutation so the previous borrow ends first.",
            "Split the value into two parts (or use `split_at_mut`) and borrow each.",
            "Use `RefCell<T>` for interior mutability when scopes overlap naturally.",
            "Iterate with `.iter_mut()` over `.iter()`.",
        ],
    },
    "E0506": {
        "title": "cannot assign to borrowed value",
        "why": "You are writing to memory that is still borrowed immutably.",
        "fixes": [
            "Drop the immutable borrow before assigning.",
            "Copy the borrowed value into a local first, then mutate the local.",
            "Use interior mutability (`Cell`, `RefCell`, `Mutex`) deliberately.",
        ],
    },
    "E0515": {
        "title": "cannot return value referencing local variable",
        "why": "The returned reference points at a local that will be dropped when the "
               "function returns - a dangling pointer.",
        "fixes": [
            "Return an owned value (`String`/`Vec`) instead of a reference.",
            "Return a reference tied to the input lifetime, e.g. `&'a str` from `&'a self`.",
            "Use `Arc<T>`/`Box<T>` if heap ownership is appropriate.",
            "Check the signature: the output lifetime must be named from an input.",
        ],
    },
    "E0597": {
        "title": "borrowed value does not live long enough",
        "why": "A borrow outlives the value it points to - the reference escapes the "
               "lifetime of its source.",
        "fixes": [
            "Ensure the value outlives the borrow (move it out of the block).",
            "Store owned data instead of references.",
            "Add an explicit lifetime annotation and check it is the right one.",
        ],
    },
    "E0596": {
        "title": "cannot borrow as mutable, as it is not declared as mutable",
        "why": "The binding must be `mut` to take a mutable borrow.",
        "fixes": [
            "Declare the binding `let mut x = ...`.",
            "If the caller owns it, accept `&mut` in the function signature.",
            "Avoid mutability by returning a new value instead.",
        ],
    },
    "E0599": {
        "title": "no method named ... found",
        "why": "The method doesn't exist on that type, or the type is behind a trait "
               "that isn't in scope, or the receiver type is wrong (e.g. needing `&mut self`).",
        "fixes": [
            "Import the trait that defines the method (`use std::iter::Iterator;`).",
            "Check the receiver: does the method take `self`, `&self`, or `&mut self`?",
            "Call the trait function explicitly: `Trait::method(x, ...)`.",
        ],
    },
}


def kb_explain(code):
    entry = KNOWLEDGE_BASE.get(code)
    if not entry:
        return None
    lines = [f"[{code}] {entry['title']}", "", "WHY:", entry["why"], "", "FIXES:"]
    lines += [f"  - {f}" for f in entry["fixes"]]
    return "\n".join(lines)


def extract_error_codes(text):
    return sorted(set(re.findall(r"\bE\d{4}\b", text)))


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
        print("[borrow] no cloud key found in .env - using local androidllm only", file=sys.stderr)
    return Router(providers)


def llm_explain(router, error_text, code=None, max_tokens=1024):
    kb_hint = ""
    if code and code in KNOWLEDGE_BASE:
        kb_hint = (f"The offline KB has this entry: {KNOWLEDGE_BASE[code]['title']}. "
                   f"Build on it, don't repeat it.")
    user = (f"{kb_hint}\n\nExplain this Rust borrow-checker error to a learner: what the "
            f"compiler is really saying, the mental model behind it, and 2-4 concrete fixes "
            f"with tiny code sketches. Avoid jargon.\n\n{error_text[:4000]}")
    messages = [
        {"role": "system", "content": "You are a patient Rust teacher. Explain ownership and "
                                      "borrowing with clarity and minimal jargon."},
        {"role": "user", "content": user},
    ]
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=0.4)
    return name, resp["choices"][0]["message"]["content"]


def cmd_tutor(args):
    router = None
    codes = extract_error_codes(args.error)
    printed = False
    for code in codes:
        entry = kb_explain(code)
        if entry:
            print(entry)
            print("=" * 40)
            printed = True
    if not printed:
        print("(no known error codes found in input - using LLM)")

    # always get the LLM's full-sentence explanation when available
    router = build_router()
    try:
        name, text = llm_explain(router, args.error, codes[0] if codes else None,
                                 max_tokens=args.max_tokens)
        print(f"\n[LLM explanation via {name}]")
        print(text)
    except Exception as e:
        print(f"\n(LLM unavailable: {e} - KB results above. Start androidllm or add a cloud key to .env)")
        return 1 if not printed else 0
    return 0


def cmd_explain_file(args):
    path = args.file
    if not Path(path).is_file():
        print("file not found:", path)
        return 1
    proc = subprocess.run(["cargo", "check"], cwd=str(Path(path).parent) if args.project else ".",
                          capture_output=True, text=True)
    output = proc.stdout + "\n" + proc.stderr
    codes = extract_error_codes(output)
    print(f"cargo check exited {proc.returncode}; error codes: {codes or 'none'}")
    if not codes:
        print("no borrow-checker errors (E0xxx) found.")
        return 0

    router = build_router()
    # offline KB pass first
    seen = set()
    for code in codes:
        if code in seen:
            continue
        seen.add(code)
        entry = kb_explain(code)
        if entry:
            print(entry)
            print("=" * 40)
    # then one LLM pass with the full output if a router is usable
    try:
        name, text = llm_explain(router, output, codes[0], max_tokens=args.max_tokens)
        print(f"\n[LLM explanation via {name}]")
        print(text)
    except Exception as e:
        print(f"(LLM unavailable: {e})")
    return 0


def cmd_kb(_args):
    for code in sorted(KNOWLEDGE_BASE):
        print(code, "-", KNOWLEDGE_BASE[code]["title"])
    print(f"\n{len(KNOWLEDGE_BASE)} errors in offline KB")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="borrow", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("tutor", help="explain a pasted borrow-checker error")
    p.add_argument("error", help="compiler error text (paste it)")
    p.add_argument("--max-tokens", type=int, default=1024)

    p = sub.add_parser("explain", help="run cargo check and explain errors")
    p.add_argument("file", help="rust file or project path")
    p.add_argument("--project", action="store_true", help="run cargo check in the file's directory")
    p.add_argument("--max-tokens", type=int, default=1024)

    sub.add_parser("kb", help="list offline knowledge base")

    args = parser.parse_args(argv)

    if args.cmd == "tutor":
        return cmd_tutor(args)
    if args.cmd == "explain":
        return cmd_explain_file(args)
    if args.cmd == "kb":
        return cmd_kb(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
