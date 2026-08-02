# Polyglot AI Agent

Code expert in **Python, TypeScript, Rust, Go, SQL** — one CLI, five
languages, model-agnostic (cloud key or local androidllm fallback).

## Quick start

```
python polyglot.py doctor
python polyglot.py detect path/to/file.py
python polyglot.py review path/to/service.py
python polyglot.py explain path/to/main.ts
python polyglot.py generate --lang rust --prompt "async file reader"
python polyglot.py port --lang go path/to/service.py
python polyglot.py review path/to/main.go --max-tokens 2048
```

## Model setup

No model is bundled. The agent talks to any OpenAI-compatible endpoint.

1. **Local (offline, $0):** run `androidllm` on the phone / local server at
   `127.0.0.1:8080`. Detected automatically.
2. **Cloud (better quality):** copy `.env.example` to `.env` and set any key.
   Cloud wins if healthy; androidllm is the automatic fallback.

Supported env keys: `OPENROUTER_KEY`, `GROQ_KEY`, `NVIDIA_NIM_KEY`,
`CEREBRAS_KEY`, `GEMINI_KEY`.

## How it works

- `languages.py` — per-language registry: extensions, aliases, toolchain
  (formatter/linter/typecheck/test/pkg), and 10 expert rules per language.
- `polyglot.py` — CLI. Language is detected by extension; the expert system
  prompt is built from the registry, so every request is tuned to the
  language being worked on.
- `shared/` — `providers.py` (OpenAI-compatible + androidllm health probe),
  `router.py` (cloud → local fallback), `env.py` (`.env` reader).

## Commands

| Command | What it does |
|---|---|
| `doctor` | Check every configured provider's health |
| `detect <file>` | Detect language by extension |
| `review <file>` | Senior code review: bugs, edge cases, perf, security, style |
| `explain <file>` | Plain explanation of what the code does |
| `generate --lang <l> <spec>` | Generate code from a spec (or stdin) |
| `port --lang <l> <file>` | Port code to another of the five languages |

## Tests

```
python -m unittest discover -s tests -v
```

## Design notes

See `docs/design.md` for the routing decision and per-language choices.
