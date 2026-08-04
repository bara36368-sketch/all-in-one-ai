# Route Optimizer

A vertical UX layer over VROOM/OR-Tools for local service dispatch, with an
offline greedy fallback so it works with zero infrastructure.

Stops live in a JSON store at `~\.all-in-one-ai\routes\stops.json` (override
with `--store` or the `ROUTE_STORE` env var). Solving is pure Python by
default (nearest-neighbor + 2-opt, haversine distance); the `vroom` method
POSTs to a VROOM server and falls back to greedy on any failure.

## Quick start

```
python route_optimizer.py stops --add "Home,40.71,-74.00,5" --add "Office,40.74,-73.99,10"
python route_optimizer.py stops                     # list
python route_optimizer.py solve --start "Depot,40.70,-74.00"
python route_optimizer.py solve --vehicle-count 3 --start "Depot,40.70,-74.00"
python route_optimizer.py solve --method vroom --vroom-url http://localhost:3000
python route_optimizer.py plan "pick up at 3 Main St, drop off downtown, 30 min total"
python route_optimizer.py report --json
```

## Stop model

Each stop: `name`, `lat`, `lng`, `duration_min`, and optional
`window_start` / `window_end` (minutes from midnight). Time windows are
enforced by the greedy solver: a stop whose window is already closed is
skipped as a candidate, and early arrivals wait until the window opens.

- `stops <file.json>` — replace the store with a JSON file (`{"stops": [...]}`)
- `stops --add "name,lat,lng,min"` — append (replace-by-name if present)
- `stops --remove <name>` — drop a stop by name

## Methods

- **greedy** — nearest-neighbor tour, then 2-opt local improvement
  (delta-based edge swaps). No network, deterministic.
- **vroom** — builds a standard VROOM payload (`vehicles` + `jobs`, `start`
  and `time_windows` when present) and POSTs via `urllib` with a short
  timeout. On any error it prints a notice and degrades to greedy.

`plan` asks the LLM (shared router: cloud key in `.env` or local androidllm
at `127.0.0.1:8080`) for a JSON stop array; on failure it prints an error
telling you to add stops manually.

## Tests

```
python -m unittest discover -s tests -v
```
