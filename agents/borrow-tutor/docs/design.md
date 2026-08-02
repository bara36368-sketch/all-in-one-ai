# Borrow Tutor - design notes

## Goal
A teaching agent for Rust's borrow checker that works even with zero model
access: the most common errors are answered instantly from an offline
knowledge base, and an LLM (cloud key or local androidllm) deepens the
answer and handles rare cases.

## Architecture
```
kb (dict: E-code -> {title, why, fixes[]})   # offline, no I/O
     |
     +--> cmd_tutor(error text)   parse E-codes -> print KB matches
     |        + always LLM pass for a full-sentence explanation
     |
     +--> cmd_explain(file)       cargo check -> extract codes -> KB + LLM
     |
     +--> cmd_kb                  list known codes
```

## Design decisions
- **KB first, LLM second.** The learning loop should never depend on a
  network call; the KB covers E0382/E0502/E0499/E0506/E0515/E0597/E0596/E0599.
- **Always add the LLM pass** in `tutor` when reachable - the KB fixes are
  terse, the LLM adds context. Errors are surfaced, never swallowed
  (fixed: a silent-failure path when KB had already printed).
- **Reuse `shared/` exactly** like the other agents: `build_router()` with
  the same 5 cloud defaults + androidllm fallback.
- `extract_error_codes` regex `\bE\d{4}\b` is the glue between raw compiler
  output and the KB.

## Failure modes
- All providers down: KB results still print; a clear notice explains how to
  enable the LLM. Return code 1 only when nothing was produced.
- `cargo` missing: `explain` prints the shell error and returns 1.

## Test coverage
- KB integrity (every entry has title/why/fixes >= 2).
- Core codes present.
- `kb_explain` known/unknown behavior.
- `extract_error_codes` extraction, dedupe, empty.
