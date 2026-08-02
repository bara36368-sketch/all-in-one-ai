# Py -> Rust Port - design notes

## Goal
A low-effort path from slow Python to fast Rust for people who know Python
but not Rust: the agent does the static analysis, chooses the hot functions,
and generates a working PyO3 scaffold + Python glue. No Rust knowledge
required to start.

## Architecture
```
analyze(file)   static AST scan -> per-function hotspot score + matched regexes
plan(file)      LLM sees the scan, picks functions to port + pyo3 strategy
port(file)      LLM writes Cargo.toml + src/lib.rs (pyfunction wrappers) + glue.py
bench(...)      timeit against a pure-Python expression
```

## Design decisions
- **Analyze is offline.** AST-based scoring with `HOT_MARKERS` (regexes),
  no model call, deterministic. `plan`/`port` need the LLM.
- **Self-recursion detection** scans the function body *minus its signature
  line* so a recursive call in the body is scored, not the `def` itself
  (fixed: the `def f(...)` line used to match and caused a false positive).
- **Portable scaffold**: `--out-dir` defaults to `<stem>_rs/` next to the
  file; writes `Cargo.toml` (pyo3 cdylib), `src/lib.rs` with `#[pyfunction]`
  wrappers, and `glue.py` that re-exports the Rust functions under the
  original Python names.
- **`--max-tokens` lives on the subparsers** (`plan`, `port`), not the root -
  so `port --max-tokens 4000` works. Gemini needs ~4000 to fit Rust +
  reasoning; 2000 truncates mid-reasoning before reaching code.
- Raw (unparseable) LLM output is saved to `port_output.md` with a warning
  instead of failing silently.
- Reuses `shared/` router: 5 cloud defaults + androidllm fallback.

## Failure modes
- LLM output too short / truncated: warning + raw file saved.
- File not Python: `analyze` reports zero hotspots.
- Rust toolchain absent: fine until `maturin develop` (documented in README).

## Test coverage
- Scoring: loops, recursion, math markers, `else` bonus.
- Self-recursion: `greet` must NOT be flagged as self-recursive (signature
  skipped), a true recursive function must be.
- Argument parsing: `--max-tokens` on `plan`/`port` subparsers.
- Output layout: scaffold directory + files naming.
