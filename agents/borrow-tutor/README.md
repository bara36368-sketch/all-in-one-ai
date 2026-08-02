# Borrow Tutor

Explains Rust borrow-checker errors and proposes fixes. A curated offline
knowledge base covers the errors every Rust learner hits; an optional LLM
adds a full-sentence explanation for anything else.

## Quick start

```
python borrow.py kb                              # list offline error codes
python borrow.py tutor "error[E0382]: use of moved value ..."
python borrow.py explain src/lib.rs               # runs cargo check, explains errors
python borrow.py explain --project .              # cargo check in project dir
```

## Offline knowledge base

Covers the classic errors with zero model calls: **E0382** (use of moved
value), **E0502** (immutable + mutable borrow), **E0499** (two mutable
borrows), **E0506** (assign to borrowed), **E0515** (return ref to local),
**E0597** (does not live long enough), **E0596** (not declared mut),
**E0599** (no method found).

Each entry has: why it happens (mental model) + 2-4 concrete fixes.

## LLM mode

When the KB doesn't cover an error (or you want a friendlier explanation),
it falls back to an LLM via the same routing as the other agents: cloud key
in `.env` or local androidllm at `127.0.0.1:8080`. `tutor` always adds the
LLM pass when reachable; `explain` runs it once over the full `cargo check`
output.

## Tests

```
python -m unittest discover -s tests -v
```
