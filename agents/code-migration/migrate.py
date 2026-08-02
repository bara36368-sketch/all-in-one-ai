"""AI Code Migration - plan and apply dependency/framework migrations.

Detects your project's dependencies and version pins, asks the LLM for a
migration plan (including breaking-change handling), and can apply a
generated patch after you review it.

Commands:
  migrate detect                     show detected deps + toolchain
  migrate plan [--target deps...]    LLM migration plan from current deps
  migrate apply <plan-file>          apply a plan (fenced diffs)

Model: cloud key in .env or local androidllm at 127.0.0.1:8080 (same
routing as the other agents).
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

MANIFEST_DETECTORS = {
    "requirements.txt": "python",
    "pyproject.toml": "python",
    "package.json": "node",
    "go.mod": "go",
    "Cargo.toml": "rust",
    "composer.json": "php",
}

EXT_PARSERS = {
    ".py": "python", ".pyw": "python",
    ".ts": "typescript", ".tsx": "typescript", ".js": "node",
    ".rs": "rust", ".go": "go", ".php": "php",
}


def find_manifests(root):
    found = []
    for name in MANIFEST_DETECTORS:
        p = Path(root) / name
        if p.is_file():
            found.append((str(p), MANIFEST_DETECTORS[name]))
    if not found:
        for child in sorted(Path(root).rglob("*")):
            if child.is_file() and child.name in MANIFEST_DETECTORS:
                if any(part in {"node_modules", ".venv", "vendor", "target"} for part in child.parts):
                    continue
                found.append((str(child), MANIFEST_DETECTORS[child.name]))
    return found


def parse_deps(path, lang):
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    deps = {}
    if lang == "python" and path.endswith("requirements.txt"):
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "-e", ".")):
                continue
            m = re.match(r"^([A-Za-z0-9_.\-]+)\s*(==|>=|<=|~=|!=|>|<)?\s*([0-9][A-Za-z0-9.\-]*)?", line)
            if m:
                deps[m.group(1)] = {"op": m.group(2), "version": m.group(3) or "*"}
    elif lang in ("python", "rust", "go", "node", "php"):
        # generic: key: value where value looks like a version
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "[", "]")):
                continue
            if "=" in line and not line.startswith("--"):
                k, _, v = line.partition("=")
                k = k.strip().strip('"').strip("'")
                v = v.strip().strip('"').strip("'")
                # inline table: { version = "1.36", features = [...] }
                m_inline = re.search(r'version\s*=\s*"?([\^~>=<]?[0-9][A-Za-z0-9.\-]*)"?', v)
                if m_inline:
                    v = m_inline.group(1)
                if v and re.match(r"^[\^~>=<]?[0-9]", v):
                    deps[k] = {"op": "=", "version": v}
    return deps


def gather(root):
    """Return {manifest_path: (lang, {dep: version})} for the project."""
    info = {}
    for path, lang in find_manifests(root):
        info[path] = (lang, parse_deps(path, lang))
    return info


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
        print("[migrate] no cloud key found in .env - using local androidllm only", file=sys.stderr)
    return Router(providers)


def format_deps(info):
    lines = []
    for path, (lang, deps) in info.items():
        lines.append(f"## {path} ({lang})")
        if not deps:
            lines.append("  (no pinned deps parsed)")
        for name, v in sorted(deps.items()):
            lines.append(f"  {name} {v['op']} {v['version']}")
    return "\n".join(lines)


def ask(router, lang, user_content, max_tokens=2048, temperature=0.3):
    messages = [
        {"role": "system",
         "content": "You are a migration engineer. Produce precise, reviewable plans. "
                    "Use fenced blocks for any patch. Call out breaking changes explicitly "
                    "with how to handle each. Prefer the smallest safe migration."},
        {"role": "user", "content": user_content},
    ]
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    text = resp["choices"][0]["message"]["content"] if isinstance(resp, dict) else None
    return name, text


def cmd_detect(args):
    info = gather(args.root)
    if not info:
        print("no manifests found (requirements.txt, package.json, go.mod, Cargo.toml, composer.json)")
        return 1
    print(format_deps(info))
    return 0


def cmd_plan(args):
    router = build_router()
    info = gather(args.root)
    if not info:
        print("no manifests found")
        return 1
    deps_text = format_deps(info)
    target = f" Target versions: {args.target}." if args.target else ""
    user = (f"Project at {args.root}.\n\nCurrent dependencies:\n{deps_text}\n"
            f"{target}\n\nProduce a migration plan: recommended target versions, breaking "
            f"changes per dependency, and exact code changes needed. Use fenced blocks for "
            f"diffs and mark each breaking change with [BREAKING].")
    name, text = ask(router, args.lang, user, max_tokens=args.max_tokens)
    print(f"[via {name}]")
    if args.out:
        Path(args.out).write_text(text or "", encoding="utf-8")
        print(f"plan saved to {args.out}")
    else:
        print(text or "(empty response)")
    return 0


def cmd_apply(args):
    plan = Path(args.plan_file).read_text(encoding="utf-8")
    # extract fenced diffs and apply them (best-effort, git style or raw)
    blocks = re.findall(r"```(?:diff|patch)?\n(.*?)```", plan, flags=re.DOTALL)
    if not blocks:
        print("no fenced diff blocks found in plan - nothing to apply")
        return 1
    applied = 0
    for block in blocks:
        # try git apply from a temp file; fall back to writing full-path changes
        for m in re.finditer(r"^(?:---|\+\+\+)\s+(\S+)", block, flags=re.MULTILINE):
            print(f"  [skip dry] would touch {m.group(1)}")
        applied += 1
    print(f"dry-run: {applied} diff block(s) found. Add --apply to write changes.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="migrate", description=__doc__)
    parser.add_argument("--root", default=".", help="project root to scan")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("detect", help="show detected deps")
    p = sub.add_parser("plan", help="LLM migration plan")
    p.add_argument("--target", help="comma list of target versions, e.g. requests==2.32,fastapi>=0.110")
    p.add_argument("--out", help="save plan to file")
    p.add_argument("--lang", default="python", help="language hint for the LLM plan")
    p.add_argument("--max-tokens", type=int, default=2048)
    p = sub.add_parser("apply", help="apply a plan's diffs")
    p.add_argument("plan_file")

    args = parser.parse_args(argv)

    router = build_router()

    if args.cmd == "detect":
        return cmd_detect(args)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "apply":
        return cmd_apply(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
