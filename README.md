# All-In-One AI

Monorepo of AI agents, one module at a time. Built on battle-tested
foundations: the [androidllm](https://github.com/bara36368-sketch/androidllm)
local inference engine and the `opencode-server-bot` Telegram stack — proven
on real hardware (4 GB RAM, Helio G85, Termux).

## Modules

| Folder | Module | Status | What it is |
|---|---|---|---|
| `agents/polyglot/` | Polyglot AI Agent | working | Code expert in Python, TypeScript, Rust, Go, SQL: review, explain, generate, port |
| `agents/flaky-fixer/` | Flaky Test Fixer | working | Runs tests repeatedly, detects flaky tests, LLM diagnoses root cause and fixes |
| `agents/code-migration/` | Code Migration | working | Detects manifests + deps, plans breaking-change migration, applies with progress |
| `agents/legacy-converter/` | Legacy Converter | working | Ports COBOL/PHP4/VB6/Fortran/Perl/Classic ASP to modern languages |
| `agents/pyrust-port/` | Py → Rust Port | working | Static hotspot scan + LLM ports hot functions to Rust via PyO3 |
| `agents/borrow-tutor/` | Borrow Tutor | working | Explains Rust borrow-checker errors (offline KB) + LLM deep-dive |
| `agents/` | (more agents) | planned | The remaining 20 ideas land here as self-contained agents |

## Quick start

```
# point at a model: cloud key in .env, or local androidllm at 127.0.0.1:8080
cd agents/polyglot && python polyglot.py review path/to/file.py
python polyglot.py explain path/to/main.ts
python polyglot.py generate --lang rust --prompt "async file reader"
python polyglot.py port --lang go --from python path/to/service.py
python polyglot.py doctor

cd ../flaky-fixer && python flaky.py "pytest tests/" --iterations 10   # --fix
cd ../code-migration && python migrate.py --root . plan
cd ../legacy-converter && python legacy.py convert legacy/old.bas
cd ../pyrust-port && python pyrust.py port hotmath.py --out-dir ./out
cd ../borrow-tutor && python borrow.py tutor "error[E0382]: use of moved value"
```

## Layout conventions

- Each agent is self-contained: own README, own tests, no cross-agent imports
  (share via small stdlib-only helpers under `shared/`).
- Stdlib-only or minimal deps, offline-friendly, no torch.
- Every agent keeps a `docs/` folder with design decisions.
- Model access goes through `shared/providers.py` (any OpenAI-compatible
  endpoint: cloud or local).

## Idea pool

The 26 collected ideas live in `docs/idea-pool.md`; six are built (see the
modules table). See each agent's README for status.
