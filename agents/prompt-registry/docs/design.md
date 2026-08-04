# Prompt Registry - design notes

## Goal
A registry of prompts/agents/skills that behaves like a miniature git:
versioned bodies, rollback, and a drift check that catches bodies edited
outside the tool. Stdlib-only, fully offline.

## Architecture
```
registry dir (--registry | PROMPT_REGISTRY | ~/.all-in-one-ai/prompts)
  <name>.md                  current body
  <name>.json                {name, version, created_at, sha256, history:[...]}
  <name>.versions/<n>.md     immutable snapshot per version
```
Every write is mirrored: the current body and a versioned snapshot for the
new version number, then the metadata. Nothing is ever deleted, which is what
makes rollback and diff possible without a real VCS.

## Design decisions
- **Plain files, git-native.** The spec asks for a "git-native" registry;
  rather than shelling out to git (not allowed here and useless when the dir
  isn't a repo), the tool *emulates* the git model with `<name>.md` +
  `<name>.json` and versioned snapshot files. The directory can be committed
  as-is and the snapshots survive.
- **Versions are monotonically increasing integers.** `add` of an existing
  entry and `rollback` both bump the counter; history entries are append-only
  with their own sha256 so `history` is a tamper-evident ledger.
- **`rollback` never rewrites the past.** It restores the target body as a
  *new* version, so every previous state stays reachable and verifiable.
- **Diff is stdlib LCS.** `lcs_diff` builds the classic DP table over
  splitlines and walks it back to emit `-`/`+`/` ` lines. No difflib's
  formatting quirks, deterministic output, and a pure function that is easy
  to unit test.
- **Drift/verify share one checksum source of truth** (`sha256_hex`): drift
  scans all entries, verify checks one; both return exit codes a CI script
  can fail on.
- Meta and version bodies live under `*.versions/` next to the two required
  files, keeping the `name.md` + `name.json` contract intact.

## Failure modes
- Corrupt/missing `name.json` -> `load_meta` returns None; every command
  reports "not found" instead of crashing.
- Unknown version in `diff`/`rollback` -> clean error, exit 1.
- Drifted body -> `drift`/`verify` report mismatch and return 1 (so CI can
  catch it), but the registry itself is untouched.

## Test coverage
- add (new -> v1, existing -> v2), get, list, history, missing-file rejects.
- diff: pure LCS output plus the subcommand against old/current/old-new.
- rollback: restores body, bumps version, appends history; unknown version
  rejected.
- drift: clean registry vs tampered body.
- verify: ok, checksum mismatch, missing entry.
- Checksum stability across identical inputs.
