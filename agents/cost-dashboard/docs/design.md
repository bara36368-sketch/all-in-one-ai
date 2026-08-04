# AI Cost Dashboard - design notes

## Goal
A dashboard that works on a phone/edge box with zero connectivity: track how
much free-tier quota each provider has consumed, alert before hitting the
cap, and warn when a provider's model catalog changes. The only network use
is the optional `catalog --fetch`; everything else reads local files.

## Architecture
```
store dir (--store | COST_STORE | ~/.all-in-one-ai/usage)
  usage.jsonl      one JSON record per `log` call
  catalogs.jsonl   one catalog snapshot per `catalog --fetch` call
```
`check`, `report`, and `alert` never touch the network.

## Design decisions
- **Providers come from `shared.env.load_env`.** The five keys already
  defined in the monorepo (`OPENROUTER_KEY`, `GROQ_KEY`, `NVIDIA_NIM_KEY`,
  `CEREBRAS_KEY`, `GEMINI_KEY`) drive both `check` and `catalog --fetch`, so
  there is exactly one source of truth for credentials.
- **The probe is injectable.** `cmd_check(probe_fn=...)` makes the "no
  network" behavior testable: tests hand it lambdas that return True/False or
  raise. The real probe treats any sub-500 HTTP response as reachable (a 404
  on `GET {base}` still proves the host is up) and swallows all exceptions.
- **Quota table is approximate and injectable.** Real free tiers change and
  vary by plan, so `FREE_TIER` is a documented estimate and `cmd_alert`
  accepts `table=` so tests (and users) can supply the real numbers.
- **Catalog change detection works offline** by diffing the *last two
  snapshots* in `catalogs.jsonl` - no live fetch needed for `alert`. Each
  snapshot stores sorted, deduped model ids so diffs are stable.
- **JSONL over a single JSON file.** Append-only means concurrent/sequential
  `log` calls never clobber each other, and a crash mid-write loses at most
  one record. Malformed lines are skipped on read.
- **`--since` parsing reuses the monorepo's `Nd|Nh|Nm` convention** (`7d`,
  `24h`, `30m`); `aggregate` accepts an injectable `now` so time-filter tests
  are deterministic.

## Failure modes
- Network off: `check` reports unreachable, `catalog --fetch` falls back to
  the last cached snapshot and returns 1; no command ever raises.
- Corrupt JSONL lines are skipped silently.
- Unknown provider in `report --provider` simply filters to nothing.

## Test coverage
- check: config built without keys, configured flags, reachable/unreachable
  via injected probes, probe raising is treated as unreachable.
- log: JSONL appended and round-trips.
- report: totals, daily breakdown, 7d/24h since-filter with injected now,
  provider filter, `--json` parseable; `parse_since` valid/invalid.
- alert: NEAR-CAP, EXCEEDED, quiet-below-threshold, pure `check_quota`.
- catalog: save/load, add/remove diff, change detection, single snapshot no
  change, `--cached` present and missing.
