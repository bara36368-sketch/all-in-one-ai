# Design: Polyglot AI Agent

Status: implemented (module 1 of all-in-one-ai)

## Goal

A single CLI agent that is genuinely good at the five languages the owner
uses most: Python, TypeScript, Rust, Go, SQL. "Good" means the system
prompt is tuned per language with real toolchain + expert rules, not a
generic "you are an AI" prompt.

## Decisions

### 1. Language detection is by extension, not by content sniffing
- Deterministic, fast, no model call. `detect_by_extension` + a small
  fallback map (`*.js` -> typescript).
- `detect` subcommand exposes it; `review`/`explain`/`port` fail loudly on
  unknown extensions instead of guessing.

### 2. Per-language expert profiles (languages.py)
- Each of the five languages carries: canonical toolchain
  (formatter/linter/typecheck/test/pkg) and 10 concrete expert rules.
- Rules are actionable and opinionated (e.g. Rust: "clippy -D warnings,
  no unwrap in non-test", SQL: "EXPLAIN ANALYZE, watch seq scans").
- `system_prompt(lang)` assembles these into the model system prompt, so
  every request is language-tuned without any fine-tuning.

### 3. Model routing reuses the proven cyberdeck pattern
- `shared/providers.py` — OpenAI-compatible `Provider` (+ `AndroidLLM` with
  `/health` probe), stdlib-only.
- `shared/router.py` — first-healthy-wins chain: cloud (if key set) -> local
  androidllm -> polite error.
- Cloud is preferred for quality; androidllm is the offline/$0 fallback and
  keeps the agent usable on 4 GB RAM / Termux hardware.
- `.env` read by `shared/env.py` from the working dir and the monorepo root
  (never commits keys; `.gitignore` excludes `.env`).

### 4. Stdlib-only, no torch
- Single dependency surface: Python 3.11+ stdlib. Fits the "must run on
  low-RAM Android/Termux" convention of the parent monorepo.

## Commands

doctor / detect / review / explain / generate / port — see README.

## Roadmap

- `polyglot.py fix <file> <error-text>` — feed a build error, get a patch.
- `--json` output mode for machine use.
- Project-level analysis (walk a directory, not just one file).
- Shell completions.
