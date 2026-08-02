# Design: AI Flaky Test Fixer

Status: implemented (module 2 of all-in-one-ai)

## Goal

Turn "run the test suite repeatedly, squint at which tests flip" into a
one-command report plus an LLM diagnosis. Flaky tests are the largest
silent time sink in CI; most teams only notice them as "failed, rerun".

## Decisions

### 1. Rerun-based detection, not log mining
- The only reliable signal is repeated execution: a test that passes and
  fails on identical input is flaky by definition. We run the command N
  times with a per-run timeout and aggregate per-test verdicts.
- Command-level fallback: if a framework's output can't be parsed, we still
  record pass/fail for the whole command so a flaky suite is never missed.

### 2. Parser per framework (flaky.py: parse_results)
- pytest, go test, cargo test, vitest/npm each emit different verdict
  formats. We parse the common forms; unknown frameworks degrade to
  command-level results rather than guessing.

### 3. LLM only for the diagnosis, never for detection
- Detection is deterministic (statistics). The LLM sees the flaky list and
  the command, and produces root-cause hypotheses + concrete fixes.
  This keeps the flaky signal trustworthy even when the model is offline
  (local androidllm) or the key is absent.

### 4. TestRun model
- Per-test accumulator: list of statuses -> passes/runs/flaky/always_fail/
  always_pass/flake_rate. Sorting puts highest flake rate first.

## Roadmap

- `--json` output for CI integration.
- JUnit XML ingestion (most CI artifacts already carry per-test results).
- Auto-applying the LLM's fix in a branch with a rerun to confirm.
