# AI Code Migration

Scan your dependency manifests, get an LLM migration plan that calls out
every breaking change, then apply it.

## Quick start

```
python migrate.py detect                       # show parsed deps per manifest
python migrate.py plan --out plan.md           # LLM migration plan (stdin/save)
python migrate.py plan --target "requests==2.32,fastapi>=0.110"
python migrate.py apply plan.md                # dry-run of plan diffs
python migrate.py --root path/to/proj detect
```

## Supported manifests

| Manifest | Lang |
|---|---|
| `requirements.txt` | python |
| `pyproject.toml` | python |
| `package.json` | node |
| `go.mod` | go |
| `Cargo.toml` | rust |
| `composer.json` | php |

`detect` walks the project for these (skipping `node_modules`, `.venv`,
`vendor`, `target`).

## How the plan works

- `detect` parses every manifest deterministically (no model).
- `plan` sends current deps + optional target pins to the LLM, which returns
  a reviewable plan: recommended versions, `[BREAKING]` changes each with how
  to handle it, and exact code diffs.
- `apply` extracts the fenced diff blocks for a dry run.

## Model

Same routing as the other agents: cloud key in `.env` or local androidllm at
`127.0.0.1:8080`.

## Tests

```
python -m unittest discover -s tests -v
```
