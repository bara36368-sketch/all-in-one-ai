# AI Flaky Test Fixer

Detect flaky tests by running your test command repeatedly, then use an LLM
to diagnose root causes and propose fixes.

## Quick start

```
# 10 runs, report only
python flaky.py "pytest tests/"

# 15 runs + LLM diagnosis
python flaky.py --fix --iterations 15 "go test ./..."

# any test command
python flaky.py --fix "cargo test"
python flaky.py "npm test"
```

## What it does

1. Runs your test command N times (default 10).
2. Parses per-test results for pytest, go test, cargo test, vitest/npm.
3. Flags tests whose pass/fail varies across runs, with flake rate.
4. With `--fix`, sends the flaky list + command to the LLM for concrete
   root-cause diagnosis (ordering, shared state, async races, env, network,
   randomness) and fixes.

## Model

Same routing as the polyglot agent: cloud key in `.env` (copy
`../../.env.example`) or local androidllm at `127.0.0.1:8080`.

## Tests

```
python -m unittest discover -s tests -v
```
