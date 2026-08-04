import datetime
import unittest
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from memory import (load_store, save_store, add, get, search, forget, parse_age,
                    prune, export_json, export_markdown, now_iso)


def make_store(path, memories=None):
    store = load_store(path)
    for key, value, tags in memories or []:
        add(store, key, value, tags=tags)
    save_store(path, store)
    return store


class TestStore(unittest.TestCase):
    def test_add_get_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mem.json"
            store = load_store(str(p))
            add(store, "lang", "python", tags=["stack"])
            save_store(str(p), store)
            store = load_store(str(p))
            rec = get(store, "lang")
            self.assertEqual(rec["value"], "python")
            self.assertEqual(rec["tags"], ["stack"])
            self.assertEqual(rec["version"], 1)
            self.assertEqual(rec["key"], "lang")
            self.assertIn("created_at", rec)
            self.assertIn("updated_at", rec)

    def test_save_load_persists(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mem.json"
            store = load_store(str(p))
            add(store, "k", "v1")
            save_store(str(p), store)
            store2 = load_store(str(p))
            self.assertEqual(get(store2, "k")["value"], "v1")


class TestUpsert(unittest.TestCase):
    def test_upsert_bumps_version(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mem.json"
            store = load_store(str(p))
            add(store, "key", "one")
            first = add(store, "key", "two")
            self.assertEqual(first["version"], 2)
            self.assertEqual(first["value"], "two")
            self.assertEqual(first["created_at"], store["memories"]["key"]["created_at"])
            self.assertGreaterEqual(first["updated_at"], first["created_at"])


class TestSearch(unittest.TestCase):
    def test_case_insensitive_substring(self):
        store = load_store("nope")
        add(store, "db", "PostgreSQL is the choice", tags=["stack"])
        add(store, "cache", "Redis", tags=["stack"])
        self.assertEqual(len(search(store, "postgres")), 1)
        self.assertEqual(len(search(store, "REDIS")), 1)
        self.assertEqual(len(search(store, "zzz")), 0)

    def test_tag_filter(self):
        store = load_store("nope")
        add(store, "a", "foo bar", tags=["alpha"])
        add(store, "b", "foo baz", tags=["beta"])
        self.assertEqual(len(search(store, "foo", tag="alpha")), 1)
        self.assertEqual(len(search(store, "foo", tag="nonexistent")), 0)


class TestForgetAndPrune(unittest.TestCase):
    def test_forget_removes(self):
        store = load_store("nope")
        add(store, "tmp", "x")
        rec = forget(store, "tmp")
        self.assertEqual(rec["key"], "tmp")
        self.assertIsNone(get(store, "tmp"))
        self.assertIsNone(forget(store, "tmp"))

    def test_prune_by_age(self):
        store = load_store("nope")
        add(store, "old", "stale")
        store["memories"]["old"]["updated_at"] = "2020-01-01T00:00:00+00:00"
        add(store, "new", "fresh")
        now = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp()
        removed = prune(store, parse_age("30d"), now=now)
        self.assertEqual(removed, ["old"])
        self.assertIn("new", store["memories"])

    def test_parse_age(self):
        self.assertEqual(parse_age("30d"), 30 * 86400)
        self.assertEqual(parse_age("12h"), 12 * 3600)
        self.assertEqual(parse_age("45m"), 45 * 60)
        with self.assertRaises(ValueError):
            parse_age("bogus")


class TestExport(unittest.TestCase):
    def test_export_json_shape(self):
        store = load_store("nope")
        add(store, "k", "v", tags=["t"])
        out = export_json(store)
        self.assertIn("version", out)
        self.assertIn("memories", out)
        self.assertEqual(out["memories"]["k"]["value"], "v")

    def test_export_markdown_shape(self):
        store = load_store("nope")
        add(store, "k", "value text", tags=["t"])
        md = export_markdown(store)
        self.assertIn("## k", md)
        self.assertIn("value text", md)
        self.assertIn("tags: t", md)


class TestCorruption(unittest.TestCase):
    def test_corrupt_file_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mem.json"
            p.write_text("{{{not valid json", encoding="utf-8")
            store = load_store(str(p))
            self.assertEqual(store["memories"], {})
            add(store, "recovered", "yes")
            save_store(str(p), store)
            self.assertEqual(get(load_store(str(p)), "recovered")["value"], "yes")

    def test_missing_file_empty(self):
        with tempfile.TemporaryDirectory() as td:
            store = load_store(str(Path(td) / "nope.json"))
            self.assertEqual(store["memories"], {})


if __name__ == "__main__":
    unittest.main()
