# AI Memory Layer - design notes

## Goal
Cross-session memory for coding agents with zero infrastructure: one JSON
file, stdlib only, deterministic CLI. Reading must never crash the agent
loop - even when the file is corrupt or missing - and every write is atomic
enough for a single-user CLI (full-file rewrite).

## Architecture
```
memory.json  {version, memories: {key: {key, value, tags[], created_at,
                                        updated_at, version}}}
   ^
load_store(path)   missing/corrupt -> empty store (never raises)
save_store(path)   mkdir parents + pretty JSON rewrite
   |
   +-> add / get / search / forget / prune / export / summarize
```

## Design decisions
- **Single JSON file, full rewrite on write.** The store is tiny (a few
  hundred memories max), so rewriting the whole file is simpler and safer
  than a custom append log. `version` is a per-record counter, not a
  corruption guard.
- **Corrupt-file recovery is first-class.** `load_store` catches
  `json.JSONDecodeError` and `OSError` and returns an empty store, so a
  half-written file (crash mid-write, editor edit) never takes down the CLI
  or an embedding agent. New writes then replace the bad file.
- **Store path resolution order:** `--store` flag > `MEMORY_STORE` env var >
  `~/.all-in-one-ai-mem/memory.json`. The env var lets wrapper scripts pin a
  shared path without touching argv; `Path.home()` keeps it per-user on
  Windows (the `~` default).
- **Upsert semantics:** existing key keeps `created_at`, refreshes
  `updated_at`, bumps `version`; tags are only replaced when `--tags` is
  given, so a bare `add` never wipes tag history.
- **Search is substring + optional tag, case-insensitive** on both key and
  value - simple, predictable, no ranking; enough for agent memory recall.
- **`prune --older-than` parses `d`/`h`/`m`** (`parse_age` -> seconds) and
  compares against `updated_at`; a memory with an unparseable timestamp is
  treated as ancient (so it gets pruned rather than surviving forever).
- **`summarize` writes `<store>.summary.md` next to the store** so the digest
  lives with the data. LLM call wrapped in try/except; no provider ->
  message + exit 1, store untouched.

## Failure modes
- Corrupt/missing store: empty store, first write heals the file.
- Bad `--older-than`: exit 1 with usage hint.
- No provider for `summarize`: clear message, nothing written.

## Test coverage
- Add/get round-trip through save+load; persistence of saved stores.
- Upsert bumps version, keeps created_at, refreshes updated_at.
- Search: case-insensitive substring, tag filter, no-match.
- Forget removes (and is idempotent-safe: second forget returns None).
- Prune: age cutoff removes only stale entries (fixed timestamps).
- `parse_age` valid units + ValueError on garbage.
- Export: JSON and markdown shapes.
- Corruption: garbage file recovers to empty store and can be re-added to.
