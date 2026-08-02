# All-In-One AI

Monorepo of AI agents, one module at a time. Built on battle-tested
foundations: the [androidllm](https://github.com/bara36368-sketch/androidllm)
local inference engine and the `opencode-server-bot` Telegram stack — proven
on real hardware (4 GB RAM, Helio G85, Termux).

## Modules

| Folder | Module | Status | What it is |
|---|---|---|---|
| `agents/polyglot/` | Polyglot AI Agent | working | Code expert in Python, TypeScript, Rust, Go, SQL: review, explain, generate, port |
| `agents/` | (more agents) | planned | The other 25 ideas land here as self-contained agents |

## Quick start

```
# point at a model: cloud key in .env, or local androidllm at 127.0.0.1:8080
cd agents/polyglot && python polyglot.py review path/to/file.py
python polyglot.py explain path/to/main.ts
python polyglot.py generate --lang rust --prompt "async file reader"
python polyglot.py port --lang go --from python path/to/service.py
python polyglot.py doctor
```

## Layout conventions

- Each agent is self-contained: own README, own tests, no cross-agent imports
  (share via small stdlib-only helpers under `shared/`).
- Stdlib-only or minimal deps, offline-friendly, no torch.
- Every agent keeps a `docs/` folder with design decisions.
- Model access goes through `shared/providers.py` (any OpenAI-compatible
  endpoint: cloud or local).

## Idea pool

The 26 collected ideas live in `docs/idea-pool.md`; the first one built is
the Polyglot AI Agent. See each agent's README for status.
