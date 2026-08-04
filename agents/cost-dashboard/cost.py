"""AI Cost Dashboard - track free-quota usage and provider catalog changes.

Keeps a local JSONL usage log, reports daily/hourly aggregates, alerts when
usage approaches the built-in free-tier quota table, and caches provider
model catalogs to spot catalog changes. Works fully offline.

Store location (first match wins):
  --store PATH, then COST_STORE, then ~/.all-in-one-ai/usage

Commands:
  cost check
  cost log <provider> [--tokens-in N] [--tokens-out M] [--cost C]
  cost report [--since 7d] [--provider P] [--json]
  cost alert [--threshold 0.8]
  cost catalog <provider> --fetch|--cached
"""
import argparse
import datetime
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env

CLOUD_PROVIDERS = (
    ("openrouter", "OPENROUTER_KEY", "https://openrouter.ai/api/v1"),
    ("groq", "GROQ_KEY", "https://api.groq.com/openai"),
    ("nvidia", "NVIDIA_NIM_KEY", "https://integrate.api.nvidia.com/v1"),
    ("cerebras", "CEREBRAS_KEY", "https://api.cerebras.ai/v1"),
    ("google", "GEMINI_KEY", "https://generativelanguage.googleapis.com/v1beta/openai"),
)

FREE_TIER = {
    "openrouter": {"daily_tokens": 1000000, "daily_requests": 1000},
    "groq": {"daily_tokens": 500000, "daily_requests": 500},
    "nvidia": {"daily_tokens": 500000, "daily_requests": 500},
    "cerebras": {"daily_tokens": 1000000, "daily_requests": 500},
    "google": {"daily_tokens": 1000000, "daily_requests": 1000},
}


def default_store():
    env_path = os.environ.get("COST_STORE")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".all-in-one-ai" / "usage"


def resolve_store(flag):
    """Resolve the store dir: flag, then env, then default."""
    if flag:
        return Path(flag).expanduser()
    return default_store()


def usage_log_path(store):
    return Path(store) / "usage.jsonl"


def catalog_log_path(store):
    return Path(store) / "catalogs.jsonl"


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def build_config(env=None):
    """Build provider config from env; keys are included for fetches."""
    env = env if env is not None else load_env()
    out = []
    for name, key_name, url in CLOUD_PROVIDERS:
        key = env.get(key_name)
        out.append({"name": name, "configured": bool(key), "key": key,
                    "url": url, "quota": FREE_TIER.get(name, {})})
    return out


def probe_url(url, timeout=5):
    """Default reachability probe: a sub-500 response counts as reachable."""
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status < 500
    except Exception:
        return False


def cmd_check(args, probe_fn=None, env=None):
    probe = probe_fn or probe_url
    for prov in build_config(env):
        if not prov["configured"]:
            print(f"{prov['name']:10} not-configured")
            continue
        ok = False
        try:
            ok = bool(probe(prov["url"]))
        except Exception:
            ok = False
        state = "reachable" if ok else "unreachable"
        print(f"{prov['name']:10} configured+{state}")
    return 0


def cmd_log(args):
    store = resolve_store(args.store)
    path = usage_log_path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"ts": now_iso(), "provider": args.provider,
              "tokens_in": args.tokens_in or 0, "tokens_out": args.tokens_out or 0,
              "cost": args.cost or 0.0}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    print(f"logged {record['provider']}: in={record['tokens_in']} "
          f"out={record['tokens_out']} cost={record['cost']}")
    return 0


def parse_since(s):
    """Parse '7d' / '24h' / '30m' into seconds; raises ValueError otherwise."""
    m = re.fullmatch(r"(\d+)\s*([dhm])", s.strip().lower())
    if not m:
        raise ValueError(f"invalid since '{s}' (use e.g. 7d, 24h, 30m)")
    n, unit = int(m.group(1)), m.group(2)
    mult = {"d": 86400, "h": 3600, "m": 60}[unit]
    return n * mult


def load_usage(store):
    """Read usage.jsonl, skipping malformed lines."""
    path = usage_log_path(store)
    if not path.is_file():
        return []
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records


def aggregate(records, since_secs=None, provider=None, now=None):
    """Aggregate records into totals plus a per-day breakdown."""
    ts = now if now is not None else datetime.datetime.now(datetime.timezone.utc).timestamp()
    cutoff = ts - since_secs if since_secs is not None else None
    days = {}
    totals = {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost": 0.0}
    for rec in records:
        if provider and rec.get("provider") != provider:
            continue
        if cutoff is not None:
            try:
                rec_ts = datetime.datetime.fromisoformat(rec["ts"]).timestamp()
            except (KeyError, ValueError, TypeError):
                rec_ts = 0.0
            if rec_ts < cutoff:
                continue
        day = rec.get("ts", "")[:10] or "unknown"
        dayrec = days.setdefault(day, {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost": 0.0})
        dayrec["calls"] += 1
        dayrec["tokens_in"] += int(rec.get("tokens_in", 0) or 0)
        dayrec["tokens_out"] += int(rec.get("tokens_out", 0) or 0)
        dayrec["cost"] += float(rec.get("cost", 0.0) or 0.0)
        totals["calls"] += 1
        totals["tokens_in"] += int(rec.get("tokens_in", 0) or 0)
        totals["tokens_out"] += int(rec.get("tokens_out", 0) or 0)
        totals["cost"] += float(rec.get("cost", 0.0) or 0.0)
    return {"totals": totals, "days": dict(sorted(days.items()))}


def cmd_report(args, now=None):
    store = resolve_store(args.store)
    try:
        since_secs = parse_since(args.since) if args.since else None
    except ValueError as e:
        print(e)
        return 1
    records = load_usage(store)
    agg = aggregate(records, since_secs=since_secs, provider=args.provider, now=now)
    if getattr(args, "json", False):
        print(json.dumps(agg, indent=2))
        return 0
    t = agg["totals"]
    print(f"calls: {t['calls']}")
    print(f"tokens_in: {t['tokens_in']}")
    print(f"tokens_out: {t['tokens_out']}")
    print(f"cost: {t['cost']:.4f}")
    if agg["days"]:
        print("daily:")
        for day, d in agg["days"].items():
            print(f"  {day}  calls={d['calls']}  in={d['tokens_in']}  "
                  f"out={d['tokens_out']}  cost={d['cost']:.4f}")
    return 0


def check_quota(usage, table, threshold=0.8):
    """Return [(provider, ratio, detail)] for usage at/above the threshold."""
    alerts = []
    for prov, quota in table.items():
        if not quota:
            continue
        total = sum(int(r.get("tokens_in", 0) or 0) + int(r.get("tokens_out", 0) or 0)
                    for r in usage if r.get("provider") == prov)
        cap = quota.get("daily_tokens", 0)
        if not cap:
            continue
        ratio = total / cap
        if ratio >= threshold:
            alerts.append((prov, ratio, f"{total} / {cap} tokens"))
    return alerts


def cmd_alert(args, table=None):
    store = resolve_store(args.store)
    usage = load_usage(store)
    table = table if table is not None else FREE_TIER
    alerts = check_quota(usage, table, threshold=args.threshold)
    if alerts:
        for prov, ratio, detail in alerts:
            flag = "EXCEEDED" if ratio >= 1.0 else "NEAR-CAP"
            print(f"{prov:10} {flag} {ratio:.0%}  ({detail})")
        print(f"{len(alerts)} alert(s)")
    else:
        print("no quota alerts")
    changed = catalog_changes(store)
    if changed:
        print("catalog changes detected:")
        for prov, added, removed in changed:
            print(f"  {prov}: +{len(added)} added, -{len(removed)} removed")
            for m in list(added)[:5]:
                print(f"    + {m}")
            for m in list(removed)[:5]:
                print(f"    - {m}")
    return 1 if alerts or changed else 0


def save_catalog(store, provider, models, ts=None):
    """Append a catalog snapshot to the catalog log; returns the record."""
    path = catalog_log_path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"ts": ts or now_iso(), "provider": provider, "models": sorted(set(models))}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    return record


def load_catalog_log(store, provider=None):
    """Load catalog snapshots, newest last, optionally filtered by provider."""
    path = catalog_log_path(store)
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if provider and rec.get("provider") != provider:
            continue
        out.append(rec)
    return out


def latest_catalog(store, provider):
    log = load_catalog_log(store, provider)
    return log[-1] if log else None


def catalog_diff(older, newer):
    """Return (added, removed) model lists between two snapshots."""
    if older is None or newer is None:
        return [], []
    a = set(older.get("models", []))
    b = set(newer.get("models", []))
    return sorted(b - a), sorted(a - b)


def catalog_changes(store):
    """Diff the last two snapshots per provider; [(prov, added, removed)]."""
    log = load_catalog_log(store)
    by_provider = {}
    for rec in log:
        by_provider.setdefault(rec["provider"], []).append(rec)
    out = []
    for prov, snaps in sorted(by_provider.items()):
        if len(snaps) >= 2:
            added, removed = catalog_diff(snaps[-2], snaps[-1])
            if added or removed:
                out.append((prov, added, removed))
    return out


def fetch_models(url, api_key=None, timeout=20):
    """Fetch a provider's model list from the OpenAI-compatible /models route."""
    req = urllib.request.Request(url.rstrip("/") + "/models", method="GET")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    return [d["id"] for d in data.get("data", [])]


def cmd_catalog(args):
    store = resolve_store(args.store)
    if getattr(args, "cached", False):
        rec = latest_catalog(store, args.provider)
        if rec is None:
            print(f"no cached catalog for '{args.provider}'")
            return 1
        print(f"cached at {rec['ts']} ({len(rec['models'])} models)")
        for m in rec["models"]:
            print(f"  {m}")
        return 0
    config = {c["name"]: c for c in build_config()}
    prov_cfg = config.get(args.provider)
    if prov_cfg is None:
        print(f"unknown provider '{args.provider}'")
        return 1
    if not prov_cfg["configured"]:
        print(f"provider '{args.provider}' not configured (no key in .env)")
        return 1
    try:
        models = fetch_models(prov_cfg["url"], api_key=prov_cfg["key"])
    except Exception as e:
        print(f"fetch failed: {e}")
        cached = latest_catalog(store, args.provider)
        if cached:
            print(f"showing cached catalog from {cached['ts']}")
            for m in cached["models"]:
                print(f"  {m}")
        return 1
    record = save_catalog(store, args.provider, models)
    print(f"cached {len(record['models'])} models for '{args.provider}' at {record['ts']}")
    for m in record["models"]:
        print(f"  {m}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cost", description=__doc__)
    parser.add_argument("--store", help="usage store dir "
                        "(default: ~/.all-in-one-ai/usage or COST_STORE)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="probe provider reachability (offline-safe)")

    p = sub.add_parser("log", help="append a usage record")
    p.add_argument("provider")
    p.add_argument("--tokens-in", type=int, default=0)
    p.add_argument("--tokens-out", type=int, default=0)
    p.add_argument("--cost", type=float, default=0.0)

    p = sub.add_parser("report", help="aggregate usage")
    p.add_argument("--since", default="7d", help="e.g. 7d, 24h, 30m")
    p.add_argument("--provider", help="filter by provider")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("alert", help="quota + catalog-change alerts")
    p.add_argument("--threshold", type=float, default=0.8)

    p = sub.add_parser("catalog", help="fetch/cached model catalog")
    p.add_argument("provider")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--fetch", action="store_true", help="fetch and cache")
    group.add_argument("--cached", action="store_true", help="show cached snapshot")

    args = parser.parse_args(argv)

    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "log":
        return cmd_log(args)
    if args.cmd == "report":
        return cmd_report(args)
    if args.cmd == "alert":
        return cmd_alert(args)
    if args.cmd == "catalog":
        return cmd_catalog(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
