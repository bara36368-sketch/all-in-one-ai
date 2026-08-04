"""Route Optimizer - vertical UX layer over VROOM/OR-Tools for local service dispatch.

Commands:
  stops   add/list/remove stops (JSON store at ~/.all-in-one-ai/routes/stops.json)
  solve   nearest-neighbor + 2-opt greedy, or POST to a VROOM server with fallback
  plan    LLM parses free-text into a stop list
  report  summary of the last solve

Distances use haversine on WGS-84 coordinates; travel time assumes a 40 km/h
average speed. The greedy solver is pure Python and runs fully offline; the
vroom method degrades back to greedy on any server failure.
"""
import argparse
import json
import math
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

AVG_KMH = 40.0
EARTH_RADIUS_KM = 6371.0
DEFAULT_INTERVALS = (1, 6, 21, 45, 90)
DEFAULT_EASE = 2.5
MIN_EASE = 1.3
MAX_EASE = 2.5


def default_store_path():
    return os.path.join(os.path.expanduser("~"), ".all-in-one-ai", "routes", "stops.json")


def resolve_store(args):
    if getattr(args, "store", None):
        return args.store
    return os.environ.get("ROUTE_STORE") or default_store_path()


def load_stops(path):
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (ValueError, OSError) as e:
        print(f"warning: could not read stop store ({e})", file=sys.stderr)
        return []
    if isinstance(data, dict):
        return data.get("stops", data.get("jobs", []))
    if isinstance(data, list):
        return [s for s in data if isinstance(s, dict)]
    return []


def save_stops(path, stops):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"stops": stops}, f, indent=2)


def parse_stop_spec(spec):
    parts = spec.split(",")
    if len(parts) < 4:
        raise ValueError(f"stop spec needs name,lat,lng,min: {spec!r}")
    name = ",".join(parts[:-3]).strip()
    lat = float(parts[-3])
    lng = float(parts[-2])
    duration_min = float(parts[-1])
    return {"name": name, "lat": lat, "lng": lng, "duration_min": duration_min,
            "window_start": None, "window_end": None}


def parse_start(spec):
    parts = spec.split(",")
    if len(parts) < 3:
        raise ValueError(f"start spec needs name,lat,lng: {spec!r}")
    name = ",".join(parts[:-2]).strip()
    return {"name": name, "lat": float(parts[-2]), "lng": float(parts[-1])}


def haversine_km(lat1, lng1, lat2, lng2):
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def travel_minutes(a, b):
    return haversine_km(a[0], a[1], b[0], b[1]) / AVG_KMH * 60.0


def _nearest_neighbor(stops, coords, depot, start_time=0.0):
    n = len(stops)
    remaining = set(range(n))
    order = []
    pos = depot
    t = start_time
    while remaining:
        best = None
        best_dist = None
        for j in remaining:
            travel = travel_minutes(pos, coords[j]) if pos is not None else 0.0
            arrival = t + travel
            s = stops[j]
            if s.get("window_end") is not None and arrival > s["window_end"] + 1e-9:
                continue
            if best is None or travel < best_dist:
                best = j
                best_dist = travel
        if best is None:
            break
        order.append(best)
        remaining.discard(best)
        travel = travel_minutes(pos, coords[best]) if pos is not None else 0.0
        arrival = t + travel
        s = stops[best]
        if s.get("window_start") is not None and arrival < s["window_start"]:
            t = s["window_start"]
        t += float(s.get("duration_min", 0.0) or 0.0)
        pos = coords[best]
    return order


def _seg_cost(a, b):
    if a is None or b is None:
        return 0.0
    return travel_minutes(a, b)


def two_opt(order, coords, depot, max_iters=100):
    n = len(order)
    if n < 4:
        return list(order)
    route = list(order)
    pts = coords
    improved = True
    iters = 0
    while improved and iters < max_iters:
        improved = False
        iters += 1
        for i in range(n):
            for k in range(i + 1, n):
                a = pts[route[i - 1]] if i > 0 else depot
                b = pts[route[i]]
                c = pts[route[k]]
                d = pts[route[k + 1]] if k + 1 < n else None
                delta = (_seg_cost(a, c) + _seg_cost(b, d)) - (_seg_cost(a, b) + _seg_cost(c, d))
                if delta < -1e-9:
                    route[i:k + 1] = reversed(route[i:k + 1])
                    improved = True
    return route


def route_schedule(route, stops, start=None, start_time=0.0):
    t = start_time
    pos = None
    if start is not None:
        pos = (float(start["lat"]), float(start["lng"]))
    out = []
    for idx in route:
        travel = travel_minutes(pos, (stops[idx]["lat"], stops[idx]["lng"])) if pos is not None else 0.0
        t += travel
        arrival = t
        s = stops[idx]
        if s.get("window_start") is not None and arrival < s["window_start"]:
            t = s["window_start"]
        t += float(s.get("duration_min", 0.0) or 0.0)
        out.append({"stop": s["name"], "index": idx,
                    "arrival_min": round(arrival, 2), "depart_min": round(t, 2)})
        pos = (s["lat"], s["lng"])
    return out


def windows_respected(route, stops, start=None, start_time=0.0):
    sch = route_schedule(route, stops, start, start_time)
    ok = True
    for entry, idx in zip(sch, route):
        s = stops[idx]
        if s.get("window_end") is not None and entry["arrival_min"] > s["window_end"] + 1e-6:
            ok = False
        if s.get("window_start") is not None and entry["depart_min"] < s["window_start"] - 1e-6:
            ok = False
    return ok


def _route_distance(order, coords, depot):
    total = 0.0
    pos = depot
    for idx in order:
        if pos is not None:
            total += haversine_km(pos[0], pos[1], coords[idx][0], coords[idx][1])
        pos = coords[idx]
    return total


def solve_greedy(stops, start=None, vehicle_count=1):
    if not stops:
        return {"routes": [], "total_distance_km": 0.0, "total_time_min": 0.0,
                "method": "greedy", "note": "no stops"}
    n = len(stops)
    coords = [(s["lat"], s["lng"]) for s in stops]
    depot = None
    if start is not None:
        depot = (float(start["lat"]), float(start["lng"]))
    order = _nearest_neighbor(stops, coords, depot)
    order = two_opt(order, coords, depot)
    if vehicle_count and vehicle_count > 1:
        groups = [order[i::vehicle_count] for i in range(vehicle_count)]
    else:
        groups = [order]
    routes = []
    total_dist = 0.0
    total_time = 0.0
    for g in groups:
        route = {"stops": [], "schedule": [], "distance_km": 0.0, "time_min": 0.0}
        if g:
            sch = route_schedule(g, stops, start)
            route["stops"] = [e["stop"] for e in sch]
            route["schedule"] = sch
            route["distance_km"] = round(_route_distance(g, coords, depot), 3)
            route["time_min"] = round(sch[-1]["depart_min"], 2)
        total_dist += route["distance_km"]
        total_time += route["time_min"]
        routes.append(route)
    return {"routes": routes, "total_distance_km": round(total_dist, 3),
            "total_time_min": round(total_time, 2), "method": "greedy", "note": ""}


def vroom_payload(stops, start=None, vehicle_count=1):
    vehicles = []
    for v in range(vehicle_count or 1):
        veh = {"id": v}
        if start is not None:
            veh["start"] = [float(start["lng"]), float(start["lat"])]
        vehicles.append(veh)
    jobs = []
    for i, s in enumerate(stops):
        job = {"id": i, "location": [float(s["lng"]), float(s["lat"])],
               "service": float(s.get("duration_min", 0.0) or 0.0)}
        ws = s.get("window_start")
        we = s.get("window_end")
        if ws is not None or we is not None:
            job["time_windows"] = [[float(ws if ws is not None else 0),
                                    float(we if we is not None else 1e9)]]
        jobs.append(job)
    return {"vehicles": vehicles, "jobs": jobs}


def parse_vroom(resp):
    routes = []
    for r in resp.get("routes", []):
        ids = [st["id"] for st in r.get("steps", []) if st.get("type") == "job"]
        routes.append(ids)
    return routes


def _http_post(url, payload, timeout=8):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def solve_vroom(stops, start=None, vehicle_count=1, post_fn=None, url=None):
    url = url or os.environ.get("VROOM_URL") or "http://localhost:3000"
    post = post_fn or _http_post
    payload = vroom_payload(stops, start=start, vehicle_count=vehicle_count)
    resp = post(url, payload)
    routes = parse_vroom(resp)
    coords = [(s["lat"], s["lng"]) for s in stops]
    depot = None
    if start is not None:
        depot = (float(start["lat"]), float(start["lng"]))
    out_routes = []
    total_dist = 0.0
    total_time = 0.0
    for g in routes:
        route = {"stops": [], "schedule": [], "distance_km": 0.0, "time_min": 0.0}
        if g:
            sch = route_schedule(g, stops, start)
            route["stops"] = [e["stop"] for e in sch]
            route["schedule"] = sch
            route["distance_km"] = round(_route_distance(g, coords, depot), 3)
            route["time_min"] = round(sch[-1]["depart_min"], 2)
        total_dist += route["distance_km"]
        total_time += route["time_min"]
        out_routes.append(route)
    return {"routes": out_routes, "total_distance_km": round(total_dist, 3),
            "total_time_min": round(total_time, 2), "method": "vroom", "note": ""}


def solve(stops, start=None, method="greedy", vehicle_count=1, vroom_url=None, post_fn=None):
    if method == "vroom":
        try:
            return solve_vroom(stops, start=start, vehicle_count=vehicle_count,
                               post_fn=post_fn, url=vroom_url)
        except Exception as e:
            result = solve_greedy(stops, start=start, vehicle_count=vehicle_count)
            result["method"] = "greedy"
            result["note"] = f"vroom failed ({e}); fell back to greedy"
            return result
    return solve_greedy(stops, start=start, vehicle_count=vehicle_count)


def format_result(result, start=None):
    lines = [f"method: {result['method']}",
             f"total: {result['total_distance_km']} km, {result['total_time_min']} min"]
    if result.get("note"):
        lines.append(f"note: {result['note']}")
    for i, r in enumerate(result.get("routes", []), 1):
        names = r.get("stops", [])
        seg = " -> ".join(names)
        if start is not None and names:
            seg = start["name"] + " -> " + seg
        lines.append(f"  route {i} ({len(names)} stops, {r['distance_km']} km, "
                     f"{r['time_min']} min): {seg}")
    return "\n".join(lines)


def last_solve_path(store):
    return os.path.join(os.path.dirname(os.path.abspath(store)), "last_solve.json")


def build_router():
    env = load_env()
    providers = []
    cloud = (
        ("openrouter", env.get("OPENROUTER_KEY"), "https://openrouter.ai/api/v1",
         "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free"),
        ("groq", env.get("GROQ_KEY"), "https://api.groq.com/openai",
         "meta-llama/llama-3.3-70b-versatile"),
        ("nvidia", env.get("NVIDIA_NIM_KEY"), "https://integrate.api.nvidia.com/v1",
         "nvidia/nemotron-3-ultra-550b-a55b"),
        ("cerebras", env.get("CEREBRAS_KEY"), "https://api.cerebras.ai/v1", "zai-glm-4.7"),
        ("google", env.get("GEMINI_KEY"), "https://generativelanguage.googleapis.com/v1beta/openai",
         "gemini-3.5-flash"),
    )
    for name, key, url, model in cloud:
        if key:
            providers.append(OpenAIProvider(url, api_key=key, model=model, name=name))
    providers.append(AndroidLLM("http://127.0.0.1:8080", model="auto", name="androidllm"))
    if not any(not isinstance(p, AndroidLLM) for p in providers):
        print("[route-optimizer] no cloud key found in .env - using local androidllm only",
              file=sys.stderr)
    return Router(providers)


def ask(router, messages, max_tokens=1024, temperature=0.3):
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    text = resp["choices"][0]["message"]["content"] if isinstance(resp, dict) else None
    return name, text


def plan_to_stops(router, text):
    name, content = ask(router, [
        {"role": "system", "content": "Parse the user's service-dispatch request into a JSON "
                                      "array of stops. Each stop: {\"name\": str, \"lat\": float, "
                                      "\"lng\": float, \"duration_min\": number, \"window_start\": "
                                      "minutes-from-midnight or null, \"window_end\": "
                                      "minutes-from-midnight or null}. Return ONLY the JSON array, "
                                      "no prose."},
        {"role": "user", "content": text},
    ])
    raw = (content or "[]").strip()
    raw = raw.replace("```json", "").replace("```", "")
    data = json.loads(raw)
    stops = []
    for item in data:
        stops.append({
            "name": str(item.get("name", "")).strip(),
            "lat": float(item["lat"]),
            "lng": float(item["lng"]),
            "duration_min": float(item.get("duration_min", 0.0) or 0.0),
            "window_start": item.get("window_start"),
            "window_end": item.get("window_end"),
        })
    return [s for s in stops if s["name"]]


def cmd_stops(args):
    store = resolve_store(args)
    stops = load_stops(store)
    changed = False
    if args.file:
        stops = load_stops(args.file)
        changed = True
    for spec in args.add or []:
        s = parse_stop_spec(spec)
        stops = [x for x in stops if x["name"] != s["name"]]
        stops.append(s)
        changed = True
    for name in args.remove or []:
        stops = [x for x in stops if x["name"] != name]
        changed = True
    if changed:
        save_stops(store, stops)
    print(f"{len(stops)} stop(s) in {store}")
    for s in stops:
        win = ""
        if s.get("window_start") is not None or s.get("window_end") is not None:
            win = f" [{s.get('window_start')}-{s.get('window_end')}]"
        print(f"  {s['name']:20} {s['lat']:.5f},{s['lng']:.5f} "
              f"{float(s.get('duration_min', 0.0) or 0.0):g}min{win}")
    return 0


def cmd_solve(args):
    store = resolve_store(args)
    stops = load_stops(store)
    if not stops:
        print("no stops in store - add some first:")
        print("  route_optimizer.py stops --add \"name,lat,lng,min\"")
        return 1
    start = parse_start(args.start) if args.start else None
    result = solve(stops, start=start, method=args.method,
                   vehicle_count=args.vehicle_count, vroom_url=args.vroom_url)
    with open(last_solve_path(store), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print(format_result(result, start=start))
    return 0


def cmd_plan(args):
    store = resolve_store(args)
    try:
        router = build_router()
        stops = plan_to_stops(router, args.txt)
    except Exception as e:
        print(f"plan failed: {e}", file=sys.stderr)
        print("could not parse stops from text - add them manually:", file=sys.stderr)
        print("  route_optimizer.py stops --add \"name,lat,lng,min\"", file=sys.stderr)
        return 1
    if not stops:
        print("plan returned no stops - add them manually with 'stops --add'", file=sys.stderr)
        return 1
    current = load_stops(store)
    for s in stops:
        current = [x for x in current if x["name"] != s["name"]]
        current.append(s)
    save_stops(store, current)
    print(f"added {len(stops)} stop(s) from plan")
    for s in stops:
        print(f"  {s['name']:20} {s['lat']:.5f},{s['lng']:.5f} "
              f"{s['duration_min']:g}min")
    return 0


def cmd_report(args):
    path = last_solve_path(resolve_store(args))
    if not os.path.isfile(path):
        print("no previous solve recorded - run 'solve' first")
        return 1
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        print(format_result(data))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="route-optimizer", description=__doc__)
    parser.add_argument("--store", default=None, help="path to the stops store")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("stops", help="manage the stop list")
    p.add_argument("file", nargs="?", default=None, help="JSON file that replaces the stop list")
    p.add_argument("--add", action="append", default=None,
                   help="append a stop as name,lat,lng,min (repeatable)")
    p.add_argument("--remove", action="append", default=None,
                   help="remove a stop by name (repeatable)")
    p.add_argument("--store", default=None, help="path to the stops store")

    p = sub.add_parser("solve", help="order stops and build vehicle routes")
    p.add_argument("--start", default=None, help="depot as name,lat,lng")
    p.add_argument("--method", choices=["greedy", "vroom"], default="greedy")
    p.add_argument("--vehicle-count", type=int, default=1)
    p.add_argument("--vroom-url", default=None, help="VROOM server base URL")
    p.add_argument("--store", default=None, help="path to the stops store")

    p = sub.add_parser("plan", help="parse free-text into stops via LLM")
    p.add_argument("txt")
    p.add_argument("--store", default=None, help="path to the stops store")

    p = sub.add_parser("report", help="summary of the last solve")
    p.add_argument("--json", action="store_true")
    p.add_argument("--store", default=None, help="path to the stops store")

    args = parser.parse_args(argv)

    if args.cmd == "stops":
        return cmd_stops(args)
    if args.cmd == "solve":
        return cmd_solve(args)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "report":
        return cmd_report(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
