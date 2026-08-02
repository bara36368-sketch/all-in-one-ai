"""Py -> Rust Port - find hot paths in a Python module and port them to Rust.

Pipeline:
  1. analyze   static scan for likely hot spots (loops, recursion, tight math)
  2. plan      LLM chooses functions worth porting + a pyo3 strategy
  3. port      generate Rust implementation + PyO3 wrapper + Python glue
  4. bench     time the pure-Python vs the Rust-backed call

Model: cloud key in .env or local androidllm at 127.0.0.1:8080.
Rust toolchain is only needed at build time (maturin/cargo).
"""
import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

HOT_MARKERS = (
    re.compile(r"for\s+\w+\s+in\s+", re.IGNORECASE),
    re.compile(r"for\s+\w+\s+in\s+range\(", re.IGNORECASE),
    re.compile(r"while\s+.+:"),
    re.compile(r"\brecursion\b", re.IGNORECASE),
    re.compile(r"\bmatmul\b|\bnp\.dot\b|\bmatrix\b", re.IGNORECASE),
    re.compile(r"\bsum\(|\bmax\(|\bmin\(|\bsort\(|\bfilter\(", re.IGNORECASE),
)


def analyze_module(path):
    """Static scan: return {function_name: {score, markers, lines}}."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    funcs = {}
    lines = text.splitlines()
    current = None
    body = []
    indent = 0
    for i, line in enumerate(lines):
        m = re.match(r"^(\s*)def\s+(\w+)\s*\(", line)
        if m:
            if current:
                funcs[current]["lines"] = body
            indent = len(m.group(1))
            current = m.group(2)
            body = [line]
            funcs[current] = {"markers": [], "lines": body, "start": i + 1}
            continue
        if current is not None:
            if line.strip() and len(line) - len(line.lstrip()) <= indent and not line.strip().startswith("#"):
                funcs[current]["lines"] = body
                current = None
            else:
                body.append(line)
    if current:
        funcs[current]["lines"] = body

    for name, info in funcs.items():
        joined = "\n".join(info["lines"])
        hits = [m.pattern for m in HOT_MARKERS if m.search(joined)]
        body_without_signature = "\n".join(info["lines"][1:])
        if re.search(rf"\b{re.escape(name)}\s*\(", body_without_signature):
            hits.append(r"self-recursion")
        score = 0
        for pat in hits:
            if "for" in pat or "while" in pat:
                score += 3
            elif "sum" in pat or "sort" in pat or "matmul" in pat or "recursion" in pat or "self-recursion" in pat:
                score += 2
            else:
                score += 1
        info["markers"] = hits
        info["score"] = score
        info["loc"] = len(info["lines"])
    return funcs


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
        print("[pyrust] no cloud key found in .env - using local androidllm only", file=sys.stderr)
    return Router(providers)


def ask(router, messages, max_tokens=2048, temperature=0.3):
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    text = resp["choices"][0]["message"]["content"] if isinstance(resp, dict) else None
    return name, text


def format_hotspots(funcs, top=6):
    ranked = sorted(funcs.items(), key=lambda kv: kv[1]["score"], reverse=True)
    lines = []
    for name, info in ranked[:top]:
        markers = ", ".join(sorted(set(info["markers"]))) or "none"
        lines.append(f"  {name:24} score={info['score']} loc={info['loc']:4} [{markers}]")
    return "\n".join(lines)


def cmd_analyze(args):
    funcs = analyze_module(args.file)
    if not funcs:
        print("no functions found")
        return 0
    print(f"{Path(args.file).name}: {len(funcs)} function(s)")
    print(format_hotspots(funcs, top=args.top))
    return 0


def cmd_plan(args):
    funcs = analyze_module(args.file)
    if not funcs:
        raise SystemExit("error: no functions found")
    router = build_router()
    hotspots = format_hotspots(funcs, top=args.top)
    user = (f"File: {args.file}\n\nHotspot analysis (score = likely CPU cost):\n{hotspots}\n\n"
            f"Recommend which functions to port to Rust via PyO3. For each: the exact function "
            f"name, why it's a hot path, expected speedup, and the PyO3 signature. Output as a "
            f"reviewable plan with fenced blocks for the Rust signatures.")
    name, text = ask(router, [
        {"role": "system", "content": "You are a Python/Rust performance engineer specializing in "
                                      "PyO3 bindings. Be precise about signatures and numpy/vec types."},
        {"role": "user", "content": user},
    ], max_tokens=args.max_tokens)
    print(f"[via {name}]")
    print(text or "(empty response)")
    return 0


def cmd_port(args):
    funcs = analyze_module(args.file)
    if not funcs:
        raise SystemExit("error: no functions found")
    text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    router = build_router()
    user = (f"Port the hot functions of this Python module to Rust using PyO3.\n\n"
            f"Source:\n```python\n{text[:12000]}\n```\n\n"
            f"Output exactly three fenced blocks in order:\n"
            f"1. `Cargo.toml` (pyo3 with abi3 feature)\n"
            f"2. `src/lib.rs` (the ported functions, #[pymodule] with a mod named after the file stem)\n"
            f"3. `glue.py` (imports the extension module and wraps it so callers see the same names)")
    name, result = ask(router, [
        {"role": "system", "content": "You are a PyO3 expert. Write correct, compiling Rust "
                                      "with abi3-py38. Handle Vec/PyList boundaries carefully."},
        {"role": "user", "content": user},
    ], max_tokens=args.max_tokens)
    blocks = re.findall(r"```(\w+)?\n(.*?)```", result, flags=re.DOTALL)
    stem = Path(args.file).stem
    out_dir = Path(args.out_dir) if args.out_dir else Path(args.file).parent / (stem + "_rs")
    out_dir.mkdir(parents=True, exist_ok=True)

    if len(blocks) >= 3:
        (out_dir / "Cargo.toml").write_text(blocks[0][1].strip() + "\n", encoding="utf-8")
        (out_dir / "src").mkdir(exist_ok=True)
        (out_dir / "src" / "lib.rs").write_text(blocks[1][1].strip() + "\n", encoding="utf-8")
        (out_dir / "glue.py").write_text(blocks[2][1].strip() + "\n", encoding="utf-8")
    else:
        (out_dir / "port_output.md").write_text(result or "", encoding="utf-8")
        print("[warning] could not parse fenced blocks - raw output saved", file=sys.stderr)

    print(f"[via {name}]")
    print(f"port scaffold written to {out_dir}")
    print("  build:  cd <dir> && python -m pip install maturin && maturin develop")
    return 0


def cmd_bench(args):
    """Benchmark a pure-Python function call. Needs a callable spec via --setup/--expr."""
    if not args.setup or not args.expr:
        print("usage: pyrust bench --setup 'from mod import func; data=range(100000)' --expr 'func(data)' "
              "--runs 5")
        return 1
    ns = {}
    try:
        exec(args.setup, ns)
    except Exception as e:
        print(f"setup error: {e}")
        return 1
    expr = args.expr
    f = lambda: exec(f"result = {expr}", ns) or ns.get("result")
    timings = []
    for _ in range(args.runs):
        t0 = time.perf_counter()
        f()
        timings.append(time.perf_counter() - t0)
    best = min(timings)
    print(f"python: best {best*1e6:.1f} us/run over {args.runs} runs")
    print("run the Rust version and compare; or pass --compare-rs <cmd> to invoke it")
    if args.compare_rs:
        import subprocess
        t0 = time.perf_counter()
        subprocess.run(args.compare_rs, shell=True, check=True)
        dt = time.perf_counter() - t0
        print(f"rust  : {dt*1e6:.1f} us/run")
        print(f"speedup: {dt/best if best else 0:.2f}x")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pyrust", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("analyze", help="static hotspot scan")
    p.add_argument("file")
    p.add_argument("--top", type=int, default=6, help="top-N hotspots")

    p = sub.add_parser("plan", help="LLM porting plan")
    p.add_argument("file")
    p.add_argument("--top", type=int, default=6)
    p.add_argument("--max-tokens", type=int, default=2048)

    p = sub.add_parser("port", help="generate Rust + PyO3 scaffold")
    p.add_argument("file")
    p.add_argument("--out-dir", help="output directory")
    p.add_argument("--max-tokens", type=int, default=2048)

    p = sub.add_parser("bench", help="benchmark a pure-Python call")
    p.add_argument("--setup", help="setup python statement")
    p.add_argument("--expr", help="expression to time")
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--compare-rs", help="command that runs the Rust equivalent")

    args = parser.parse_args(argv)

    if args.cmd == "analyze":
        return cmd_analyze(args)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "port":
        return cmd_port(args)
    if args.cmd == "bench":
        return cmd_bench(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
