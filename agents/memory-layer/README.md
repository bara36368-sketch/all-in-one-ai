# AI Memory Layer

A persistent, file-based key/value memory store for coding agents - a simpler
stand-in for Mem0/Letta. Every agent session reads and writes the same JSON
store, so context survives across sessions. Stdlib only.

Store location (first match wins):
1. `--store <path>` global flag
2. `MEMORY_STORE` environment variable
3. `~/.all-in-one-ai-mem/memory.json`

## Quick start

```
python memory.py add "project" "fastapi + postgres, async sqlalchemy"
python memory.py add --tags stack,db "project" "fastapi + sqlite"
python memory.py get "project"                    # value + metadata
python memory.py search fastapi --tag db          # case-insensitive + tag filter
python memory.py list                             # python memory.py list --json
python memory.py forget "project"
python memory.py prune --older-than 30d           # also 12h, 45m
python memory.py summarize                        # optional LLM digest
python memory.py export --format json|markdown
```

Every `add` on an existing key updates the value and bumps a `version`
counter while keeping `created_at`; `updated_at` is refreshed. `prune`
deletes memories whose `updated_at` is older than the given age.

## LLM digest

`summarize` asks the same router as the other agents (cloud key in `.env` or
local androidllm at `127.0.0.1:8080`) to distill all memories into a compact
cross-session digest, written next to the store as `<store>.summary.md`. If
no provider is reachable it fails gracefully with a message and writes
nothing.

## Tests

```
python -m unittest discover -s tests -v
```
