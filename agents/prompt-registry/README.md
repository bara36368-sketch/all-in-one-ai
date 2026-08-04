# Prompt Registry

A CLI-first, git-native registry of prompts, agents, and skills with version
history, drift detection, and rollback. Each entry is plain files, so the
whole registry can live in a git repo.

## Quick start

```powershell
python prompts.py add rag-agent .\rag-agent.md
python prompts.py list
python prompts.py get rag-agent
python prompts.py history rag-agent
python prompts.py diff rag-agent 1
python prompts.py diff rag-agent 1 2
python prompts.py rollback rag-agent 1
python prompts.py drift
python prompts.py verify rag-agent
```

## Registry location

Priority order: `--registry PATH`, then `PROMPT_REGISTRY`, then
`~\.all-in-one-ai\prompts\`.

## Layout

An entry `name` is stored as:

- `name.md` — current body
- `name.json` — metadata (`version`, `created_at`, `sha256`, `history`)
- `name.versions/<n>.md` — immutable versioned snapshots

Versions are integers and auto-increment on every `add` and `rollback`.
`rollback` restores a historical body **as a new version** so history is
never rewritten. `drift` and `verify` detect bodies that were edited outside
the registry by comparing a live `sha256` against the stored checksum.

## Tests

```
python -m unittest discover -s tests
```
