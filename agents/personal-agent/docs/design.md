# Personal AI Agent - design notes

## Goal
Give a small, local-language workflow one searchable place to look: notes,
email and calendar files are copied into a single inbox, indexed with
tf-idf, and digestible in one LLM call (or an offline summary when no model
is reachable). Stdlib only, Windows paths throughout.

## Architecture
```
add <file> --kind      copy into notes|mail|calendar/, tokenize, update index.json
scan <dir> --kind      add every file from a directory
search <query> --k     tf-idf ranking over the inbox, top-k with snippets
digest --since 24h     LLM short digest -> digests/YYYY-MM-DD.md, offline fallback
today                  items whose mtime is today, grouped by kind
stats                  counts by kind + index size
```

## Design decisions
- **One index.json per store.** Each item stores its token counts, the raw
  text (for snippets/digests) and its mtime. Document frequencies are
  recomputed on every write so the file is always consistent.
- **Smoothed idf** `log((N+1)/(df+1)) + 1` avoids division-by-zero for terms
  absent from the corpus and matches common practice.
- **mtime as the date source.** `today` and `digest --since` both use file
  mtime, so copying an old email does not re-date it (copy2 preserves the
  source timestamp). Tests set mtimes explicitly.
- **Copy, don't move.** Source files stay put; the inbox owns its copies.
  Name collisions get a numeric suffix (`same-1.txt`).
- **Graceful LLM degradation.** `build_router` is guarded; a failure prints
  an offline digest grouped by kind rather than erroring.
- **Corrupt index recovery.** `load_index` degrades to an empty index on
  JSON/IO errors instead of crashing.

## Failure modes
- Missing file / directory on `add`/`scan`: error to stderr, exit 1.
- LLM down: offline grouped summary, exit 0.
- Corrupt `index.json`: empty index, next add rebuilds it.

## Test coverage
- add roundtrip, kind routing to subfolders, collision suffixes, missing file.
- scan imports multiple files.
- tf-idf ranks the high-tf doc first, honors `--k`, no-match handling.
- digest offline fallback groups by kind; no-recent-items path.
- `today` mtime filtering; stats counts; store resolution (flag/env).
