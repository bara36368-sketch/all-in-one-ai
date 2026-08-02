# Design: AI Code Migration

Status: implemented (module 3 of all-in-one-ai)

## Goal

Make "upgrade this project's dependencies" a repeatable, reviewable,
breaking-change-aware flow instead of a trial-and-error ritual.

## Decisions

### 1. Deterministic detection, LLM for the plan
- `detect`/`parse_deps` are pure and offline: manifest discovery + per-lang
  parsing. The model is only consulted for the migration plan, so the tool
  still reports accurately when offline.

### 2. Manifest-first, not language-first
- Detection keys off manifest files (requirements.txt, pyproject.toml,
  package.json, go.mod, Cargo.toml, composer.json). Parsers are per-language
  but share a `dep -> {op, version}` shape so `format_deps` and the LLM
  prompt are uniform.

### 3. Breaking changes are first-class
- The prompt demands each breaking change be marked `[BREAKING]` with an
  explicit handling step, and diffs in fenced blocks. This is the reviewable
  artifact; `apply` is deliberately a dry run today rather than blindly
  writing the filesystem.

## Roadmap

- Real `apply` using `git apply` on temp files + conflict reporting.
- Lockfile-aware upgrades (pip-compile, cargo update) instead of only pins.
- Changelog-aware pin suggestion (map each dep to its release notes).
