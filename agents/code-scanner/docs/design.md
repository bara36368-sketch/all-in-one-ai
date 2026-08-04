# AI-Code Scanner - design notes

## Goal
A zero-cost, offline security scanner for AI-generated code. The finding
should be a full sentence humans understand plus an actionable fix, not just
a regex hit - and it should work with no model, no network, no deps.

## Architecture
```
PATTERNS (dict: name -> {severity, message, fix, langs?, regex})
   |
   +-> scan_text(text, langs)   line-by-line regex pass -> findings
   |        |
   |        +--> _scan_file(path)      adds file field, resolves langs by ext
   |        +--> collect_findings(path)  dir scan, skips vendor dirs
   |
   +-> filter_severity(findings, min)   critical > high > medium > low
   |
   +-> format_report / report_json      grouping + human-language output
   +-> cmd_report --llm                 optional LLM deep-dive
```

## Design decisions
- **Line-based regex scan, not AST.** Cheap, dependency-free, works across
  all eight target languages with one pattern. Known tradeoff: it is a
  heuristic and can false-positive on strings that merely *describe* a
  vulnerability (like this agent's own pattern DB).
- **`langs` gate on patterns.** `os.system` and `pickle.loads` only run on
  Python, `innerHTML` only on js/ts, `unserialize` only on PHP. Patterns
  without `langs` apply everywhere. When the extension is unknown, every
  pattern runs as a best-effort fallback.
- **Severity rank table** (`critical=4 ... low=1`) powers `--min-severity`,
  which keeps everything at or above the cutoff. The spec's choices are
  `high|medium|low`; `critical` findings are always shown.
- **Same `shared/` router** as every other agent for `report --llm`; the
  offline path never touches it. The deep-dive is wrapped in try/except and
  capped at the first 40 findings to keep the prompt small.
- **Skip directories** mirror the migration agent's list so a repo-wide scan
  doesn't crawl build outputs or vendored deps.

## Failure modes
- Unreadable file (OSError): skipped, scan continues.
- No provider for `--llm`: offline report still printed, clear notice.
- Non-source files: ignored by extension allowlist.

## Test coverage
- Detection: SQL concat (and the safe parameterized negative), eval, pickle,
  yaml, hardcoded secret, xss language scoping, no-match.
- Severity: rank ordering, high-cutoff filtering, default = show all.
- Reporting: JSON shape, text grouping, extension filtering in dir scans.
