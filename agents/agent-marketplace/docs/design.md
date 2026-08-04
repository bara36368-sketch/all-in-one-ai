# Agent Marketplace - design notes

## Goal
A lightweight CLI registry for Agent Cards (JSON manifests) with validation,
search, and filtering - no server, no daemon, no dependencies. This closes
the "GNAP spec-without-CLI" gap from the idea pool with a plain file-based
registry.

## Architecture
```
registry dir (--registry | AGENT_REGISTRY | ~/.all-in-one-ai/marketplace)
  index.json   {"version": 1, "cards": {name: card}}
```
All state lives in one JSON index; `add`/`remove` rewrite it atomically via
`save_registry` (write-then-rename is skipped: single process, small file).

## Design decisions
- **Single JSON index, not per-card files.** Simpler `list`/`search` (one
  read), duplicate detection is a dict key check, and it matches the existing
  `memory-layer` store pattern.
- **Validation is a pure function** (`validate_card`) returning an error
  list, so `add` and `validate` share the exact same rules and tests target
  it directly. Version regex: `^\d+\.\d+(\.\d+)?$`.
- **`stored_at` is added on add** so the registry is auditable without
  touching the source card. The card body is otherwise stored as-is.
- **Search is a substring scan** over name/description/category/tags/commands/
  author/repo (case-insensitive) - plenty for a small registry, stdlib-only.
- **`list` supports both filters and `--json`** for scripting; filters apply
  before sorting so JSON output is deterministic.
- No LLM calls, no network: the marketplace is a catalog of manifests, not a
  live index.

## Failure modes
- Corrupt `index.json` degrades to an empty registry (never crashes).
- `add` of an invalid card returns 1 and leaves the index untouched.
- `remove`/`show` of a missing name returns 1 with a clear message.

## Test coverage
- init creates the index; add+list round-trip; duplicate names rejected.
- Validation: missing required field, bad version, non-object payload.
- search across description and tags; remove (present/missing); show; JSON
  list output parseable and filterable; registry resolution (flag > env).
