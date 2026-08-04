"""AI-Code Scanner - offline security scanner with human-language findings.

Scans source files (py, js, ts, go, rs, java, php, rb) against a curated
regex pattern database covering SQL injection, command injection, dynamic
code execution, insecure deserialization, hardcoded secrets, weak crypto,
path traversal, XSS, SSRF and weak password hashing. Everything is offline;
an optional LLM deep-dive (`report --llm`) layers model insight on top.

Commands:
  scanner scan <path> [--min-severity high|medium|low]
  scanner report <path> [--format text|json] [--llm]
  scanner check <file>

Model (optional): cloud key in .env or local androidllm at 127.0.0.1:8080.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

EXT_LANGS = {
    ".py": ("py",),
    ".js": ("js",),
    ".ts": ("ts",),
    ".tsx": ("ts",),
    ".go": ("go",),
    ".rs": ("rs",),
    ".java": ("java",),
    ".php": ("php",),
    ".rb": ("rb",),
}

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "vendor",
             "target", "dist", "build"}

SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}
SEVERITY_ORDER = ("critical", "high", "medium", "low")

PATTERNS = {
    "sql-concat": {
        "severity": "critical",
        "message": "SQL query built by string concatenation - SQL injection risk.",
        "fix": "Use parameterized queries / prepared statements and never embed user input in SQL text.",
        "regex": re.compile(
            r"""(?i)['"](?:select|insert|update|delete)\b.{0,120}?['"]\s*[+%]"""
            r"""|f['"](?:select|insert|update|delete)\b.{0,120}?\{"""),
    },
    "pickle-loads": {
        "severity": "critical",
        "message": "pickle.loads() on untrusted data - arbitrary code execution.",
        "fix": "Prefer JSON or another safe format; never unpickle untrusted input.",
        "regex": re.compile(r"\bpickle\.loads?\s*\("),
        "langs": ("py",),
    },
    "private-key": {
        "severity": "critical",
        "message": "Private key material embedded in source.",
        "fix": "Store keys in a secret manager and never commit them; revoke the exposed key.",
        "regex": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"),
    },
    "os-system": {
        "severity": "high",
        "message": "os.system() runs a shell command.",
        "fix": "Use subprocess with a list argument (no shell) and validate the command.",
        "regex": re.compile(r"\bos\.system\s*\("),
        "langs": ("py",),
    },
    "shell-true": {
        "severity": "high",
        "message": "shell=True executes the command via a shell - command injection risk.",
        "fix": "Pass a list of arguments without shell=True and avoid interpolating user input.",
        "regex": re.compile(r"shell\s*=\s*true", re.IGNORECASE),
        "langs": ("py",),
    },
    "eval-exec": {
        "severity": "high",
        "message": "Dynamic code execution (eval/exec/compile).",
        "fix": "Avoid evaluating strings as code; use safe parsers and allowlists.",
        "regex": re.compile(r"""(?i)\b(?:eval|exec|compile|create_function)\s*\("""),
    },
    "command-concat": {
        "severity": "high",
        "message": "Shell command built by string concatenation - command injection risk.",
        "fix": "Pass arguments as a list (no shell) and validate inputs against an allowlist.",
        "regex": re.compile(
            r"""(?i)\b(?:system|popen|exec|spawn|os\.system|process\.spawn|child_process)\s*\(\s*["'][^"']*["']\s*[+%]"""),
    },
    "hardcoded-secret": {
        "severity": "high",
        "message": "Hardcoded credential (api key / password / token / secret).",
        "fix": "Move secrets to environment variables or a secret store; rotate any exposed value.",
        "regex": re.compile(
            r"""(?i)(?:api[_-]?key|secret|password|passwd|token|access[_-]?key|client[_-]?secret)\s*[:=]\s*["'][^"']{6,}["']"""),
    },
    "aws-access-key": {
        "severity": "high",
        "message": "Hardcoded AWS access key (AKIA...).",
        "fix": "Use IAM roles or SSO; rotate the leaked key immediately.",
        "regex": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    },
    "weak-des": {
        "severity": "high",
        "message": "DES/3DES encryption is deprecated and cryptographically weak.",
        "fix": "Use AES-256-GCM for symmetric encryption.",
        "regex": re.compile(r"\b(?:des|3des)\b", re.IGNORECASE),
    },
    "yaml-load": {
        "severity": "high",
        "message": "yaml.load() without a safe Loader - deserialization risk.",
        "fix": "Use yaml.safe_load() or a safe Loader.",
        "regex": re.compile(r"\byaml\.load\s*\("),
        "langs": ("py",),
    },
    "xss-innerhtml": {
        "severity": "high",
        "message": "Unsafe HTML injection (innerHTML/insertAdjacentHTML/document.write) - XSS risk.",
        "fix": "Use textContent, escape output, or a safe templating layer (React escapes by default).",
        "regex": re.compile(
            r"""(?i)(?:innerHTML|outerHTML)\s*[+]?=|\binsertAdjacentHTML\s*\(|\bdocument\.write\s*\(|\bdangerouslySetInnerHTML\b"""),
        "langs": ("js", "ts"),
    },
    "php-unserialize": {
        "severity": "high",
        "message": "unserialize() on untrusted data - PHP object injection.",
        "fix": "Use json_decode and validate object shapes; never unserialize user input.",
        "regex": re.compile(r"\bunserialize\s*\("),
        "langs": ("php",),
    },
    "subprocess-spawn": {
        "severity": "medium",
        "message": "External process spawned via subprocess.",
        "fix": "Validate that the command and its arguments cannot be influenced by user input.",
        "regex": re.compile(r"\bsubprocess\.(?:popen|call|run|check_output|check_call)\s*\("),
        "langs": ("py",),
    },
    "weak-md5-sha1": {
        "severity": "medium",
        "message": "Weak hash algorithm (md5/sha1) - cryptographically broken.",
        "fix": "Use SHA-256 or stronger; for passwords use Argon2/bcrypt/scrypt.",
        "regex": re.compile(r"\b(?:md5|sha1)\s*\("),
    },
    "predictable-rng": {
        "severity": "medium",
        "message": "random.Random() is a predictable PRNG - not for security.",
        "fix": "Use secrets/random_bytes (Python secrets, Go crypto/rand) for tokens and keys.",
        "regex": re.compile(r"\brandom\.Random\s*\("),
    },
    "path-traversal": {
        "severity": "medium",
        "message": "File path built by concatenation - path traversal risk.",
        "fix": "Resolve and validate paths so the final path stays under a trusted root.",
        "regex": re.compile(
            r"""(?i)(?:open|fopen|file_put_contents|read_text|write_text|path\.join|joinpath|new\s+File)\s*\(\s*["'][^"']*[/\\][^"']*["']\s*[+]"""
            r"""|(?:open|read_text|write_text|path\.join|joinpath)\s*\(\s*f["'][^"']*[/\\][^"']*\{"""),
    },
    "ssrf": {
        "severity": "medium",
        "message": "Network request to a URL from a variable - SSRF risk.",
        "fix": "Validate/normalize target hosts, block private ranges, use an allowlist of domains.",
        "regex": re.compile(
            r"""(?i)(?:requests\.(?:get|post|put|delete|request|head)|urlopen|httpx\.(?:get|post)|fetch)\s*\(\s*[a-z_$][a-z0-9_$.\[\]]*"""),
    },
    "weak-password-hash": {
        "severity": "medium",
        "message": "Password hashed with a weak algorithm (md5/sha1).",
        "fix": "Hash passwords with Argon2/bcrypt/scrypt and a per-user salt.",
        "regex": re.compile(
            r"""(?i)\b(?:md5|sha1)\s*\([^)]{0,60}password|password\s*[:=][^;,\n]{0,40}(?:md5|sha1)\s*\("""),
    },
}


def scan_text(text, langs=None):
    """Return findings for source text. langs=None runs every pattern."""
    findings = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for name, pat in PATTERNS.items():
            pl = pat.get("langs")
            if pl and langs is not None and not (set(pl) & set(langs)):
                continue
            if pat["regex"].search(line):
                findings.append({
                    "pattern": name,
                    "line": lineno,
                    "code": line.strip()[:120],
                    "severity": pat["severity"],
                    "message": pat["message"],
                    "fix": pat["fix"],
                })
    return findings


def _scan_file(path):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    langs = EXT_LANGS.get(path.suffix.lower())
    out = []
    for f in scan_text(text, langs):
        d = dict(f)
        d["file"] = str(path)
        out.append(d)
    return out


def collect_findings(path):
    """Scan a file or a directory tree; returns findings with a 'file' key."""
    p = Path(path)
    findings = []
    if p.is_file():
        findings.extend(_scan_file(p))
        return findings
    for child in sorted(p.rglob("*")):
        if not child.is_file() or child.suffix.lower() not in EXT_LANGS:
            continue
        if any(part in SKIP_DIRS for part in child.parts):
            continue
        findings.extend(_scan_file(child))
    return findings


def filter_severity(findings, min_severity="low"):
    min_rank = SEVERITY_RANK.get(min_severity, SEVERITY_RANK["low"])
    return [f for f in findings if SEVERITY_RANK.get(f["severity"], 1) >= min_rank]


def format_report(findings):
    """Group findings by severity: file:line + human-language message + fix."""
    groups = {}
    for f in findings:
        groups.setdefault(f["severity"], []).append(f)
    lines = []
    for sev in SEVERITY_ORDER:
        for f in groups.get(sev, []):
            lines.append(f"[{sev.upper()}] {f['file']}:{f['line']} ({f['pattern']})")
            lines.append(f"  {f['message']}")
            lines.append(f"  FIX: {f['fix']}")
    return "\n".join(lines)


def report_json(path, min_severity="low"):
    findings = filter_severity(collect_findings(path), min_severity)
    return {
        "path": str(path),
        "min_severity": min_severity,
        "total": len(findings),
        "by_severity": {s: sum(1 for f in findings if f["severity"] == s)
                        for s in SEVERITY_ORDER},
        "findings": findings,
    }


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
        print("[scanner] no cloud key found in .env - using local androidllm only", file=sys.stderr)
    return Router(providers)


def ask(router, system, user, max_tokens=1024, temperature=0.7):
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    return name, resp["choices"][0]["message"]["content"]


def cmd_scan(args):
    findings = filter_severity(collect_findings(args.path), args.min_severity)
    if not findings:
        print("no findings")
        return 0
    for f in findings:
        print(f"{f['file']}:{f['line']} [{f['severity']}] {f['pattern']}: {f['message']}")
    counts = {s: sum(1 for x in findings if x["severity"] == s) for s in SEVERITY_ORDER}
    summary = ", ".join(f"{s}={counts[s]}" for s in SEVERITY_ORDER if counts[s])
    print(f"{len(findings)} finding(s) ({summary})")
    return 0


def cmd_report(args):
    findings = collect_findings(args.path)
    if args.format == "json":
        print(json.dumps(report_json(args.path, "low"), indent=2))
    else:
        print(format_report(findings))
    if args.llm:
        if not findings:
            print("(no findings to deep-dive)")
        else:
            try:
                router = build_router()
                summary = "\n".join(
                    f"- {f['file']}:{f['line']} [{f['severity']}] {f['pattern']}: {f['message']}"
                    for f in findings[:40])
                name, text = ask(
                    router,
                    "You are a senior application security engineer. Explain the most "
                    "important vulnerabilities below, why they matter, and give concrete "
                    "fix guidance.",
                    f"Security scan findings:\n{summary}",
                    max_tokens=args.max_tokens)
                print(f"\n[LLM deep-dive via {name}]")
                print(text or "(empty response)")
            except Exception as e:
                print(f"(LLM unavailable: {e})")
    return 0


def cmd_check(args):
    if not Path(args.file).is_file():
        print("file not found:", args.file)
        return 1
    findings = _scan_file(Path(args.file))
    if not findings:
        print("no findings")
        return 0
    for f in findings:
        print(f"{f['line']} [{f['severity']}] {f['pattern']}: {f['message']}")
        print(f"    {f['code']}")
        print(f"    FIX: {f['fix']}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="scanner", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("scan", help="recursive scan of a file or directory")
    p.add_argument("path")
    p.add_argument("--min-severity", choices=("high", "medium", "low"), default="low",
                   help="only report findings at or above this severity")

    p = sub.add_parser("report", help="findings grouped by severity (text or json)")
    p.add_argument("path")
    p.add_argument("--format", choices=("text", "json"), default="text")
    p.add_argument("--llm", action="store_true", help="add an LLM deep-dive of the findings")
    p.add_argument("--max-tokens", type=int, default=1024)

    p = sub.add_parser("check", help="scan a single file")
    p.add_argument("file")

    args = parser.parse_args(argv)

    if args.cmd == "scan":
        return cmd_scan(args)
    if args.cmd == "report":
        return cmd_report(args)
    if args.cmd == "check":
        return cmd_check(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
