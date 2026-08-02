"""AI Flaky Test Fixer - detect flaky tests and diagnose root causes.

Run a test command N times, record per-test results across runs, flag any
test that is not consistently passing, then ask an LLM for a root-cause
diagnosis and fix.

Commands:
  flaky <command> [--iterations N] [--timeout S]   detect flaky tests
  flaky --fix <command> [--iterations N]           detect + LLM diagnosis

Model: cloud key in .env or local androidllm at 127.0.0.1:8080 (same
routing as the polyglot agent).
"""
import argparse
import shlex
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

SUPPORTED_CMDS = ("pytest", "go test", "cargo test", "npm test", "yarn test", "vitest", "python -m unittest")


class TestRun:
    def __init__(self, name):
        self.name = name
        self.results = []  # list of "pass"/"fail"

    def add(self, status):
        self.results.append(status)

    @property
    def passes(self):
        return self.results.count("pass")

    @property
    def runs(self):
        return len(self.results)

    @property
    def flaky(self):
        return self.passes > 0 and self.passes < self.runs

    @property
    def always_fail(self):
        return self.passes == 0 and self.runs > 0

    @property
    def always_pass(self):
        return self.passes == self.runs

    @property
    def flake_rate(self):
        return 1.0 - (self.passes / self.runs) if self.runs else 0.0


def detect_framework(cmd):
    c = cmd.lower()
    if "pytest" in c:
        return "pytest"
    if "cargo test" in c:
        return "cargo test"
    if "go test" in c:
        return "go test"
    if "unittest" in c:
        return "unittest"
    if "vitest" in c:
        return "vitest"
    if "npm test" in c or "yarn test" in c:
        return "node"
    return "unknown"


def parse_results(cmd, output):
    """Parse test output into per-test results. Returns {test_name: [status]}."""
    fw = detect_framework(cmd)
    results = defaultdict(list)
    if fw == "pytest":
        current = None
        for line in output.splitlines():
            line = line.strip()
            if "::" in line and (line.startswith("PASSED") or line.startswith("FAILED")):
                pass
            if line.startswith("PASSED "):
                t = line[len("PASSED "):].strip()
                results[t].append("pass")
            elif line.startswith("FAILED "):
                t = line[len("FAILED "):].strip()
                results[t].append("fail")
            elif "PASSED" in line and " " in line and not line.startswith("="):
                t = line.split(" ")[0].strip()
                if t:
                    results[t].append("pass")
            elif "FAILED" in line and " " in line and not line.startswith("="):
                t = line.split(" ")[0].strip()
                if t:
                    results[t].append("fail")
    elif fw == "unittest":
        for line in output.splitlines():
            line = line.strip()
            if "..." not in line:
                continue
            head, _, verdict = line.rpartition("...")
            verdict = verdict.strip()
            if verdict in ("ok", "OK"):
                results[head.strip()].append("pass")
            elif verdict in ("FAIL", "FAILED", "ERROR"):
                results[head.strip()].append("fail")
    elif fw == "go test":
        for line in output.splitlines():
            line = line.strip()
            for marker, status in (("--- PASS:", "pass"), ("--- FAIL:", "fail")):
                if line.startswith(marker):
                    name = line[len(marker):].strip()
                    results[name].append(status)
                    break
    elif fw == "cargo test":
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("test "):
                parts = line.split()
                if len(parts) >= 3:
                    name = parts[1]
                    verdict = parts[-1]
                    if verdict == "ok":
                        results[name].append("pass")
                    elif verdict == "FAILED":
                        results[name].append("fail")
    elif fw == "node" or fw == "vitest":
        # very loose: lines like "✓ name" or "✗ name" or "PASS name"
        for line in output.splitlines():
            line = line.strip()
            for marker, status in (("✓", "pass"), ("PASS", "pass"), ("✗", "fail"), ("FAIL", "fail")):
                if line.startswith(marker):
                    name = line[len(marker):].strip().split("(")[0].strip()
                    if name:
                        results[name].append(status)
                    break
    return dict(results)


def run_once(cmd, timeout):
    t0 = time.time()
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        output = r.stdout + "\n" + r.stderr
        return r.returncode == 0, output, time.time() - t0
    except subprocess.TimeoutExpired:
        return False, "TIMEOUT\n", time.time() - t0
    except OSError as e:
        return False, f"OSError: {e}\n", time.time() - t0


def collect(cmd, iterations, timeout):
    """Run the command N times, aggregate per-test results."""
    aggregated = defaultdict(list)
    timings = []
    for i in range(1, iterations + 1):
        ok, output, dt = run_once(cmd, timeout)
        timings.append(dt)
        parsed = parse_results(cmd, output)
        if not parsed:
            # command-level result if per-test parsing found nothing
            if not ok:
                aggregated["<command>"].append("fail")
            else:
                aggregated["<command>"].append("pass")
        for name, statuses in parsed.items():
            for s in statuses:
                aggregated[name].append(s)
        print(f"  run {i}/{iterations} {'PASS' if ok else 'FAIL'} ({dt:.1f}s)", file=sys.stderr)
    runs = {}
    for name, statuses in aggregated.items():
        if not statuses:
            continue
        run = TestRun(name)
        for s in statuses:
            run.add(s)
        runs[name] = run
    return runs


def summarize(runs):
    lines = []
    for run in sorted(runs.values(), key=lambda r: r.flake_rate, reverse=True):
        if run.flaky:
            lines.append(f"  FLAKY  {run.name}: pass {run.passes}/{run.runs} "
                         f"(flake rate {run.flake_rate:.0%})")
        elif run.always_fail:
            lines.append(f"  FAIL   {run.name}: pass {run.passes}/{run.runs}")
    return lines


def diagnose(router, cmd, runs):
    flaky = [r for r in runs.values() if r.flaky]
    if not flaky:
        return "no flaky tests found - nothing to diagnose"
    detail = []
    for r in flaky:
        detail.append(f"- {r.name}: passed {r.passes}/{r.runs} across runs")
    user = (
        f"The following tests are flaky (pass/fail varies across identical runs):\n"
        + "\n".join(detail) + "\n\n"
        f"Their test command is: {cmd}\n\n"
        "Give a root-cause diagnosis per test (likely culprits: ordering, shared "
        "state, timing/async races, environment, network, randomness) and a concrete "
        "fix for each. Be specific, not generic."
    )
    messages = [
        {"role": "system", "content": "You are a senior test-infrastructure engineer. "
                                      "Diagnose flaky tests precisely and pragmatically."},
        {"role": "user", "content": user},
    ]
    name, resp = router.route(messages, max_tokens=1024, temperature=0.3)
    return f"[via {name}]\n{resp['choices'][0]['message']['content']}"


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
        print("[flaky] no cloud key found in .env - using local androidllm only", file=sys.stderr)
    return Router(providers)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="flaky", description=__doc__)
    parser.add_argument("--iterations", type=int, default=10, help="number of runs (default 10)")
    parser.add_argument("--timeout", type=int, default=600, help="per-run timeout seconds")
    parser.add_argument("--fix", action="store_true", help="also ask the LLM for diagnosis/fix")
    parser.add_argument("cmd", nargs="+", help="test command, e.g. pytest tests/")
    args = parser.parse_args(argv)

    cmd = " ".join(args.cmd)
    runs = collect(cmd, args.iterations, args.timeout)

    print("\n=== Flaky test report ===")
    lines = summarize(runs)
    if not lines:
        print("  no flaky tests detected (all consistently passing)") 
    else:
        print("\n".join(lines))

    router = None
    if args.fix:
        router = build_router()
        print("\n=== Diagnosis ===")
        try:
            print(diagnose(router, cmd, runs))
        except Exception as e:
            print(f"  error: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
