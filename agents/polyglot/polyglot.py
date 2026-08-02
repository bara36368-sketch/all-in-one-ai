"""Polyglot AI Agent CLI — code expert in Python, TypeScript, Rust, Go, SQL.

Commands:
  doctor                      check provider connectivity
  detect <file>               detect language of a file
  review <file>               senior code review for detected language
  explain <file>              explain what the code does
  generate --lang <l> <spec>  generate code from a spec
  port --lang <l> <file>      port code to another language

Model: any OpenAI-compatible endpoint. Cloud key in .env (e.g. OPENROUTER_KEY,
GROQ_KEY, NIM_KEY) or local androidllm at 127.0.0.1:8080. Cloud wins if
healthy, then androidllm as fallback.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import get, load_env
from shared.providers import AndroidLLM, OpenAIProvider, ProviderError
from shared.router import Router
from languages import detect_by_extension, detect_by_name, list_languages, system_prompt


DEFAULT_MODELS = {
    "openrouter": "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free",
    "groq": "meta-llama/llama-3.3-70b-versatile",
    "nvidia": "nvidia/nemotron-3-ultra-550b-a55b",
    "cerebras": "zai-glm-4.7",
    "google": "gemini-3.5-flash",
}


def build_router():
    env = load_env()
    providers = []

    cloud_conf = (
        ("openrouter", env.get("OPENROUTER_KEY"), "https://openrouter.ai/api/v1",
         DEFAULT_MODELS["openrouter"]),
        ("groq", env.get("GROQ_KEY"), "https://api.groq.com/openai", DEFAULT_MODELS["groq"]),
        ("nvidia", env.get("NVIDIA_NIM_KEY"), "https://integrate.api.nvidia.com/v1",
         DEFAULT_MODELS["nvidia"]),
        ("cerebras", env.get("CEREBRAS_KEY"), "https://api.cerebras.ai/v1",
         DEFAULT_MODELS["cerebras"]),
        ("google", env.get("GEMINI_KEY"), "https://generativelanguage.googleapis.com/v1beta/openai",
         DEFAULT_MODELS["google"]),
    )
    for name, key, url, model in cloud_conf:
        if key:
            providers.append(OpenAIProvider(url, api_key=key, model=model, name=name))

    local = AndroidLLM("http://127.0.0.1:8080", model="auto", name="androidllm")
    providers.append(local)

    if not any(not isinstance(p, AndroidLLM) for p in providers):
        print("[polyglot] no cloud key found in .env - using local androidllm only", file=sys.stderr)
    return Router(providers)


def ask(router, lang, user_content, max_tokens=1024, temperature=0.4):
    messages = [{"role": "system", "content": system_prompt(lang)},
                {"role": "user", "content": user_content}]
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    text = None
    if isinstance(resp, dict):
        try:
            text = resp["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            text = None
    return name, text


def read_file(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise SystemExit(f"error: cannot read {path}: {e}")


def cmd_doctor(router):
    print("polyglot agent - provider health")
    ok = False
    for p in router.providers:
        try:
            healthy = bool(p.health())
        except Exception:
            healthy = False
        print(f"  {p.name:12} {'OK ' if healthy else 'DOWN'}")
        ok = ok or healthy
    if not ok:
        print("no provider reachable - start androidllm or set a cloud key in .env")
        return 1
    return 0


def cmd_detect(router, args):
    lang = detect_by_extension(args.file)
    if not lang:
        print("unknown language (agent knows: python, typescript, rust, go, sql)")
        return 1
    print(lang)
    return 0


def cmd_review(router, args):
    lang = detect_by_extension(args.file)
    if not lang:
        raise SystemExit("error: unsupported file extension")
    code = read_file(args.file)
    user = (f"Review this {lang} code as a senior engineer. Report: correctness, "
            f"edge cases, performance, security, style, and concrete fixes with line refs.\n\n"
            f"```{lang}\n{code}\n```")
    name, text = ask(router, lang, user, max_tokens=args.max_tokens)
    print(f"[via {name}]")
    print(text or "(empty response)")
    return 0


def cmd_explain(router, args):
    lang = detect_by_extension(args.file)
    if not lang:
        raise SystemExit("error: unsupported file extension")
    code = read_file(args.file)
    user = (f"Explain what this {lang} code does: purpose, flow, key decisions, "
            f"and any smells. Be concise and precise.\n\n```{lang}\n{code}\n```")
    name, text = ask(router, lang, user, max_tokens=args.max_tokens)
    print(f"[via {name}]")
    print(text or "(empty response)")
    return 0


def cmd_generate(router, args):
    lang = detect_by_name(args.lang)
    if not lang:
        raise SystemExit(f"error: unknown language '{args.lang}' (choose from {', '.join(list_languages())})")
    spec = args.prompt or (sys.stdin.read() if not sys.stdin.isatty() else "")
    if not spec:
        raise SystemExit("error: provide a spec via --prompt or stdin")
    user = (f"Generate production-quality {lang} code for:\n{spec}\n\n"
            f"Return only the code inside a fenced block, plus 3 lines max of setup notes.")
    name, text = ask(router, lang, user, max_tokens=args.max_tokens)
    print(f"[via {name}]")
    print(text or "(empty response)")
    return 0


def cmd_port(router, args):
    src_lang = detect_by_extension(args.file)
    if not src_lang:
        raise SystemExit("error: unsupported source file extension")
    dst_lang = detect_by_name(args.lang)
    if not dst_lang:
        raise SystemExit(f"error: unknown target language '{args.lang}'")
    if dst_lang == src_lang:
        raise SystemExit("error: source and target are the same language")
    code = read_file(args.file)
    user = (f"Port this {src_lang} code to {dst_lang}. Preserve behavior and edge cases; "
            f"follow {dst_lang} idioms, not a literal translation. Include equivalent "
            f"tests/guards.\n\nSource ({src_lang}):\n```{src_lang}\n{code}\n```")
    name, text = ask(router, dst_lang, user, max_tokens=args.max_tokens)
    print(f"[via {name}]")
    print(text or "(empty response)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="polyglot", description=__doc__)
    parser.add_argument("--max-tokens", type=int, default=1024, help="max output tokens")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="check provider connectivity")

    p = sub.add_parser("detect", help="detect language of a file")
    p.add_argument("file")

    p = sub.add_parser("review", help="senior code review")
    p.add_argument("file")

    p = sub.add_parser("explain", help="explain code")
    p.add_argument("file")

    p = sub.add_parser("generate", help="generate code from spec")
    p.add_argument("--lang", required=True, help="python|typescript|rust|go|sql")
    p.add_argument("--prompt", help="spec text (or pipe via stdin)")

    p = sub.add_parser("port", help="port code to another language")
    p.add_argument("--lang", required=True, help="target language")
    p.add_argument("file")

    args = parser.parse_args(argv)

    router = build_router()

    if args.cmd == "doctor":
        return cmd_doctor(router)
    if args.cmd == "detect":
        return cmd_detect(router, args)
    if args.cmd == "review":
        return cmd_review(router, args)
    if args.cmd == "explain":
        return cmd_explain(router, args)
    if args.cmd == "generate":
        return cmd_generate(router, args)
    if args.cmd == "port":
        return cmd_port(router, args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
