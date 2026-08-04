# AI Cost Dashboard

Tracks free-tier quota usage per provider, aggregates a local usage log, and
spots provider catalog changes - all fully offline. No telemetry, no server,
no dependencies beyond stdlib.

## Quick start

```powershell
python cost.py check
python cost.py log groq --tokens-in 8000 --tokens-out 2500
python cost.py log google --tokens-in 12000 --tokens-out 3000 --cost 0.0
python cost.py report --since 7d
python cost.py report --provider groq --json
python cost.py alert --threshold 0.8
python cost.py catalog groq --fetch
python cost.py catalog groq --cached
```

## Store location

Priority order: `--store PATH`, then `COST_STORE`, then
`~\.all-in-one-ai\usage\`. `usage.jsonl` holds the usage log and
`catalogs.jsonl` holds provider model-catalog snapshots.

## What it does

- `check` reads the five provider keys from `.env` and reports each as
  `not-configured`, `configured+reachable`, or `configured+unreachable`.
  A failed/offline probe is never a crash.
- `log` appends a JSONL record.
- `report` aggregates calls/tokens/cost with a `--since 7d|24h|30m` filter,
  optional `--provider`, and `--json` output; also prints a daily breakdown.
- `alert` compares logged token usage against the built-in free-tier quota
  table (approximate) and flags `NEAR-CAP` / `EXCEEDED`; it also diffs the
  last two cached catalog snapshots to detect model additions/removals.
- `catalog --fetch` pulls a provider's model list and appends a snapshot;
  `--cached` shows the latest one.

## Tests

```
python -m unittest discover -s tests
```
