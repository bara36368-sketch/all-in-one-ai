"""AI Legacy Converter - port legacy code (COBOL/PHP4/VB6) to modern languages.

Detects the legacy language from extensions, sends the source to the LLM
with a strict porting prompt (preserve behavior, target-language idioms,
equivalent tests), and writes the result next to the original.

Commands:
  legacy detect <file>          detect legacy language
  legacy plan <file>            LLM migration plan (steps + risks)
  legacy convert <file> [--out-lang go|python|typescript]   port code + tests
  legacy batch <dir>            convert every legacy file in a directory

Model: cloud key in .env or local androidllm at 127.0.0.1:8080.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

LEGACY = {
    "cobol": {"extensions": {".cob", ".cbl", ".cobol", ".cpy"}, "modern": ["python", "go", "typescript"]},
    "php4": {"extensions": {".php", ".php3", ".php4"}, "modern": ["typescript", "go", "python"]},
    "vb6": {"extensions": {".bas", ".frm", ".cls", ".vbp", ".vb"}, "modern": ["typescript", "python", "go"]},
    "fortran": {"extensions": {".f", ".f77", ".for"}, "modern": ["python", "go"]},
    "perl": {"extensions": {".pl", ".pm"}, "modern": ["python", "go", "typescript"]},
    "classic_asp": {"extensions": {".asp"}, "modern": ["typescript", "go"]},
}

MODERN_EXT = {
    "python": ".py", "go": ".go", "typescript": ".ts", "rust": ".rs", "javascript": ".js",
}


def detect_legacy(path):
    ext = Path(path).suffix.lower()
    for lang, prof in LEGACY.items():
        if ext in prof["extensions"]:
            return lang
    return None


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
        print("[legacy] no cloud key found in .env - using local androidllm only", file=sys.stderr)
    return Router(providers)


def ask(router, messages, max_tokens=2048, temperature=0.3):
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    text = resp["choices"][0]["message"]["content"] if isinstance(resp, dict) else None
    return name, text


def system_for(src_lang, dst_lang):
    return (
        f"You are a senior modernization engineer. You convert {src_lang.upper()} code to "
        f"{dst_lang}. You preserve behavior exactly, including edge cases and error handling. "
        f"You never write a literal 1:1 transliteration: you write idiomatic {dst_lang}. "
        f"Every converted file includes equivalent tests."
    )


def extract_code(text):
    """Return (main_code, extra_blocks) from fenced blocks; fallback to whole text."""
    blocks = re.findall(r"```(\w*)\n(.*?)```", text, flags=re.DOTALL)
    if not blocks:
        return text.strip(), []
    main = None
    extras = []
    for lang, code in blocks:
        code = code.strip()
        if main is None and code:
            main = code
        elif code:
            extras.append(code)
    if main is None:
        main = blocks[0][1].strip()
    return main, extras


def cmd_plan(args):
    src = detect_legacy(args.file)
    if not src:
        raise SystemExit(f"error: '{args.file}' is not a recognized legacy file "
                         f"({', '.join(sorted(LEGACY))})")
    code = Path(args.file).read_text(encoding="utf-8", errors="replace")
    router = build_router()
    user = (f"Source: {src.upper()} file {args.file}\n\n{code[:12000]}\n\n"
            f"Produce a migration plan: steps, risks, data-type pitfalls, and which "
            f"{'modern languages are best' if not args.out_lang else args.out_lang} targets.")
    name, text = ask(router, [
        {"role": "system", "content": system_for(src, args.out_lang or "python")},
        {"role": "user", "content": user},
    ], max_tokens=args.max_tokens)
    print(f"[via {name}]")
    if args.out:
        Path(args.out).write_text(text or "", encoding="utf-8")
        print(f"plan saved to {args.out}")
    else:
        print(text or "(empty response)")
    return 0


def cmd_convert(args):
    src = detect_legacy(args.file)
    if not src:
        raise SystemExit(f"error: '{args.file}' is not a recognized legacy file")
    dst = args.out_lang or LEGACY[src]["modern"][0]
    code = Path(args.file).read_text(encoding="utf-8", errors="replace")
    router = build_router()
    user = (f"Convert this {src.upper()} code to idiomatic {dst}. Output ONLY fenced code: "
            f"first block = the program/module, second block = tests.\n\n"
            f"```{src}\n{code[:16000]}\n```")
    name, text = ask(router, [
        {"role": "system", "content": system_for(src, dst)},
        {"role": "user", "content": user},
    ], max_tokens=args.max_tokens)
    main_code, extras = extract_code(text)
    ext = MODERN_EXT.get(dst, ".txt")
    out_path = Path(args.file).with_suffix(ext)
    if args.out_dir:
        out_path = Path(args.out_dir) / (Path(args.file).stem + ext)
        out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(main_code + "\n", encoding="utf-8")
    print(f"[via {name}]")
    print(f"converted {args.file} ({src}) -> {out_path} ({dst})")
    if extras:
        test_path = out_path.with_name(out_path.stem + "_test" + ext)
        test_path.write_text("\n\n".join(extras) + "\n", encoding="utf-8")
        print(f"  tests written to {test_path}")
    return 0


def cmd_batch(args):
    files = [str(p) for p in Path(args.dir).rglob("*") if detect_legacy(str(p))]
    if not files:
        print("no legacy files found")
        return 0
    print(f"found {len(files)} legacy file(s)")
    for f in files:
        try:
            sys.argv = ["legacy", "convert", "--out-lang", args.out_lang, f]
            cmd_convert(argparse.Namespace(
                file=f, out_lang=args.out_lang, out_dir=args.out_dir, max_tokens=args.max_tokens))
        except SystemExit as e:
            print(f"  skip {f}: {e}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="legacy", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("detect", help="detect legacy language of a file")
    p.add_argument("file")

    p = sub.add_parser("plan", help="LLM migration plan")
    p.add_argument("file")
    p.add_argument("--out", help="save plan to file")
    p.add_argument("--out-lang", choices=["python", "go", "typescript", "rust", "javascript"],
                   help="target language for planning")
    p.add_argument("--max-tokens", type=int, default=2048)

    p = sub.add_parser("convert", help="port legacy code + tests")
    p.add_argument("file")
    p.add_argument("--out-lang", choices=["python", "go", "typescript", "rust", "javascript"],
                   help="target language (default: first modern pick)")
    p.add_argument("--out-dir", help="write output here instead of next to source")
    p.add_argument("--max-tokens", type=int, default=2048)

    p = sub.add_parser("batch", help="convert every legacy file in a directory")
    p.add_argument("dir")
    p.add_argument("--out-lang", required=True, choices=["python", "go", "typescript", "rust", "javascript"])
    p.add_argument("--out-dir", help="write output here")
    p.add_argument("--max-tokens", type=int, default=2048)

    args = parser.parse_args(argv)

    if args.cmd == "detect":
        src = detect_legacy(args.file)
        if not src:
            print("unknown legacy language")
            return 1
        print(src)
        return 0
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "convert":
        return cmd_convert(args)
    if args.cmd == "batch":
        return cmd_batch(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
