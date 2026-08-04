# Route Optimizer - design notes

## Goal
Let a dispatcher turn a list of stops into ordered vehicle routes without
standing up OR-Tools or VROOM. The greedy path is pure Python and offline;
VROOM is an optional accelerator that must never break the flow.

## Architecture
```
stops          JSON store management (add/list/remove/replace-by-file)
solve          greedy (NN + 2-opt) or vroom (HTTP POST) with greedy fallback
plan           LLM parses free text -> stop list, manual-fallback on failure
report         summary of the last solve (saved next to the store)
```

## Design decisions
- **Haversine distance on WGS-84** (`EARTH_RADIUS_KM`), travel time assumes
  `AVG_KMH = 40`. Simple, deterministic, no geocoding dependency.
- **Nearest-neighbor then 2-opt.** The 2-opt loop uses edge-delta math
  (only the two affected edges are re-evaluated per move) and accepts moves
  strictly better than `1e-9`. The inner loop scans `k = i+1 .. n-1`, not
  `i+2` - the 2-element segment reversal is what removes a crossing route;
  skipping it produced routes that were never improved (fixed).
- **Time windows in the solver, not after.** `_nearest_neighbor` only offers
  candidates whose `arrival <= window_end` (waiting allowed), and
  `route_schedule` advances time by service + waiting so `depart >= window_start`.
  `windows_respected` re-checks a produced route for tests.
- **VROOM payload is standard** (`start`/`location` as `[lng, lat]`,
  `time_windows` when set). Parsing only reads `type == "job"` steps.
  The POST goes through an injectable `post_fn` so tests can fake success or
  failure without a server; default `_http_post` uses `urllib` with an 8 s
  timeout. Any exception in the vroom path falls back to greedy and records
  a `note`.
- **Store is plain JSON** at `~/.all-in-one-ai/routes/stops.json`, resolved
  by `resolve_store` (`--store` beats `ROUTE_STORE` beats the default).
  A corrupt or missing store loads as an empty list with a warning.
- **`plan` never hard-fails the user**: all LLM errors print a hint to add
  stops manually and return exit code 1.
- Reuses `shared/` router: 5 cloud defaults + androidllm fallback.

## Failure modes
- VROOM server down / unreachable: greedy fallback + `note`.
- Malformed stop spec: `parse_stop_spec` raises a readable ValueError.
- No stops in store: `solve` prints a hint and returns 1.
- LLM returns non-JSON: caught, manual-fallback error printed.
- Corrupt store JSON: warning + fresh list.

## Test coverage
- Haversine: known value (1 deg lon at the equator), zero distance, symmetry.
- Greedy: output order shorter than input order, 2-opt removes a crossing,
  windows respected, vehicle splitting (2 routes, all stops once).
- Vroom: payload shape, response parsing, fallback when `post_fn` raises,
  success path order.
- Stops CLI: add/list/remove roundtrip, file replace, commas in names.
- Solve/report CLI: no-stops exit 1, JSON report shape, report-before-solve.
- Plan: LLM failure path (monkeypatched `build_router` raising) returns 1,
  LLM JSON parsing, success adds stops.
