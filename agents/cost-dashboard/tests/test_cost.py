import argparse
import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from cost import (
    aggregate,
    build_config,
    catalog_changes,
    catalog_diff,
    check_quota,
    cmd_alert,
    cmd_catalog,
    cmd_check,
    cmd_log,
    cmd_report,
    load_catalog_log,
    load_usage,
    parse_since,
    save_catalog,
)


class CostBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = str(Path(self.tmp.name) / "usage")
        self.now = datetime(2026, 8, 3, 12, 0, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.tmp.cleanup()

    def _log(self, provider, tokens_in, tokens_out, cost=0.0, ts=None):
        rec = {"ts": ts or self.now.isoformat(timespec="seconds"),
               "provider": provider, "tokens_in": tokens_in,
               "tokens_out": tokens_out, "cost": cost}
        p = Path(self.store) / "usage.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        return rec


class TestCheck(CostBase):
    def test_build_config_without_keys(self):
        config = build_config({})
        self.assertEqual(len(config), 5)
        for prov in config:
            self.assertFalse(prov["configured"])

    def test_build_config_with_keys(self):
        env = {"OPENROUTER_KEY": "k1", "GROQ_KEY": "k2"}
        config = {c["name"]: c for c in build_config(env)}
        self.assertTrue(config["openrouter"]["configured"])
        self.assertTrue(config["groq"]["configured"])
        self.assertFalse(config["google"]["configured"])

    def test_check_all_not_configured(self):
        ns = argparse.Namespace(store=self.store)
        env = {}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_check(ns, probe_fn=lambda url: True, env=env), 0)
        self.assertIn("not-configured", out.getvalue())

    def test_check_reachable_and_unreachable(self):
        ns = argparse.Namespace(store=self.store)
        env = {"OPENROUTER_KEY": "k", "GROQ_KEY": "k"}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_check(
                ns, probe_fn=lambda url: "openrouter" in url, env=env), 0)
        self.assertIn("configured+reachable", out.getvalue())
        self.assertIn("configured+unreachable", out.getvalue())
        self.assertIn("not-configured", out.getvalue())

    def test_check_probe_raises_is_unreachable(self):
        ns = argparse.Namespace(store=self.store)
        env = {"GEMINI_KEY": "k"}

        def boom(url):
            raise OSError("offline")

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_check(ns, probe_fn=boom, env=env), 0)
        self.assertIn("configured+unreachable", out.getvalue())


class TestLogReport(CostBase):
    def test_log_appends_jsonl(self):
        ns = argparse.Namespace(store=self.store, provider="groq",
                                tokens_in=100, tokens_out=50, cost=0.0)
        self.assertEqual(cmd_log(ns), 0)
        records = load_usage(self.store)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["provider"], "groq")
        self.assertEqual(records[0]["tokens_in"], 100)

    def test_aggregate_totals(self):
        self._log("groq", 100, 50, ts="2026-08-01T10:00:00+00:00")
        self._log("groq", 200, 60, cost=0.01, ts="2026-08-02T10:00:00+00:00")
        agg = aggregate(load_usage(self.store), now=self.now.timestamp())
        self.assertEqual(agg["totals"]["calls"], 2)
        self.assertEqual(agg["totals"]["tokens_in"], 300)
        self.assertEqual(agg["totals"]["tokens_out"], 110)
        self.assertAlmostEqual(agg["totals"]["cost"], 0.01)

    def test_aggregate_daily_breakdown(self):
        self._log("groq", 10, 0, ts="2026-08-01T10:00:00+00:00")
        self._log("groq", 20, 0, ts="2026-08-02T10:00:00+00:00")
        agg = aggregate(load_usage(self.store), now=self.now.timestamp())
        self.assertEqual(list(agg["days"].keys()), ["2026-08-01", "2026-08-02"])

    def test_report_since_7d_filters_old(self):
        old = (self.now - timedelta(days=30)).isoformat(timespec="seconds")
        self._log("groq", 999, 0, ts=old)
        self._log("groq", 1, 0, ts=self.now.isoformat(timespec="seconds"))
        ns = argparse.Namespace(store=self.store, since="7d", provider=None, json=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_report(ns, now=self.now.timestamp()), 0)
        self.assertIn("tokens_in: 1", out.getvalue())

    def test_report_since_24h(self):
        yday = (self.now - timedelta(hours=25)).isoformat(timespec="seconds")
        self._log("groq", 999, 0, ts=yday)
        ns = argparse.Namespace(store=self.store, since="24h", provider=None, json=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_report(ns, now=self.now.timestamp()), 0)
        self.assertIn("tokens_in: 0", out.getvalue())

    def test_report_provider_filter(self):
        self._log("groq", 100, 0, ts=self.now.isoformat(timespec="seconds"))
        self._log("google", 200, 0, ts=self.now.isoformat(timespec="seconds"))
        ns = argparse.Namespace(store=self.store, since=None, provider="groq", json=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_report(ns, now=self.now.timestamp()), 0)
        self.assertIn("tokens_in: 100", out.getvalue())

    def test_report_json_parseable(self):
        self._log("groq", 100, 0, ts=self.now.isoformat(timespec="seconds"))
        ns = argparse.Namespace(store=self.store, since=None, provider=None, json=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_report(ns, now=self.now.timestamp()), 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["totals"]["tokens_in"], 100)

    def test_parse_since(self):
        self.assertEqual(parse_since("7d"), 7 * 86400)
        self.assertEqual(parse_since("24h"), 24 * 3600)
        self.assertEqual(parse_since("30m"), 30 * 60)
        with self.assertRaises(ValueError):
            parse_since("bogus")


class TestQuotaAlert(CostBase):
    def test_alert_flags_near_cap(self):
        self._log("groq", 400000, 0, ts=self.now.isoformat(timespec="seconds"))
        table = {"groq": {"daily_tokens": 500000}, "google": {"daily_tokens": 1000000}}
        ns = argparse.Namespace(store=self.store, threshold=0.8)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_alert(ns, table=table), 1)
        self.assertIn("groq", out.getvalue())
        self.assertIn("NEAR-CAP", out.getvalue())

    def test_alert_flags_exceeded(self):
        self._log("groq", 600000, 0, ts=self.now.isoformat(timespec="seconds"))
        table = {"groq": {"daily_tokens": 500000}}
        ns = argparse.Namespace(store=self.store, threshold=0.8)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_alert(ns, table=table), 1)
        self.assertIn("EXCEEDED", out.getvalue())

    def test_alert_quiet_below_threshold(self):
        self._log("groq", 100, 0, ts=self.now.isoformat(timespec="seconds"))
        table = {"groq": {"daily_tokens": 500000}}
        ns = argparse.Namespace(store=self.store, threshold=0.8)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_alert(ns, table=table), 0)
        self.assertIn("no quota alerts", out.getvalue())

    def test_check_quota_pure(self):
        usage = [{"provider": "groq", "tokens_in": 400000, "tokens_out": 0}]
        alerts = check_quota(usage, {"groq": {"daily_tokens": 500000}}, threshold=0.8)
        self.assertEqual(alerts[0][0], "groq")
        self.assertAlmostEqual(alerts[0][1], 0.8)
        self.assertEqual(check_quota(usage, {"google": {"daily_tokens": 1000000}}), [])


class TestCatalog(CostBase):
    def test_save_and_load_catalog(self):
        save_catalog(self.store, "groq", ["a", "b", "a"], ts="2026-08-01T00:00:00+00:00")
        log = load_catalog_log(self.store, "groq")
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["models"], ["a", "b"])

    def test_catalog_diff_added_removed(self):
        older = {"models": ["a", "b", "c"]}
        newer = {"models": ["b", "c", "d"]}
        added, removed = catalog_diff(older, newer)
        self.assertEqual(added, ["d"])
        self.assertEqual(removed, ["a"])

    def test_catalog_changes_detected(self):
        save_catalog(self.store, "groq", ["a", "b"], ts="2026-08-01T00:00:00+00:00")
        save_catalog(self.store, "groq", ["b", "c"], ts="2026-08-02T00:00:00+00:00")
        changes = catalog_changes(self.store)
        self.assertEqual(len(changes), 1)
        prov, added, removed = changes[0]
        self.assertEqual(prov, "groq")
        self.assertEqual(added, ["c"])
        self.assertEqual(removed, ["a"])

    def test_catalog_single_snapshot_no_change(self):
        save_catalog(self.store, "groq", ["a"], ts="2026-08-01T00:00:00+00:00")
        self.assertEqual(catalog_changes(self.store), [])

    def test_cmd_catalog_cached(self):
        save_catalog(self.store, "groq", ["a", "b"], ts="2026-08-01T00:00:00+00:00")
        ns = argparse.Namespace(store=self.store, provider="groq", cached=True, fetch=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_catalog(ns), 0)
        self.assertIn("cached at", out.getvalue())
        self.assertIn("a", out.getvalue())

    def test_cmd_catalog_cached_missing(self):
        ns = argparse.Namespace(store=self.store, provider="groq", cached=True, fetch=False)
        self.assertNotEqual(cmd_catalog(ns), 0)


if __name__ == "__main__":
    unittest.main()
