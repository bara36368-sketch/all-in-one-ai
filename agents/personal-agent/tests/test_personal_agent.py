import datetime
import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import personal_agent as pa


def write_file(td, name, text):
    p = Path(td) / name
    p.write_text(text, encoding="utf-8")
    return p


def set_mtime(p, when):
    ts = when.timestamp()
    os.utime(p, (ts, ts))


class TestAdd(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.mkdtemp()
        self.store = Path(self._td) / "inbox"

    def tearDown(self):
        shutil.rmtree(self._td, ignore_errors=True)

    def test_add_roundtrip(self):
        src = write_file(self._td, "hello.txt", "Hello world, hello again!")
        item = pa.add_file(self.store, src, "note")
        self.assertTrue((self.store / "notes" / "hello.txt").is_file())
        self.assertEqual(item["kind"], "note")
        index = pa.load_index(self.store)
        self.assertEqual(len(index["items"]), 1)
        self.assertEqual(index["items"][0]["terms"]["hello"], 2)
        self.assertEqual(index["items"][0]["terms"]["world"], 1)

    def test_kind_routing(self):
        for kind, sub in (("note", "notes"), ("mail", "mail"), ("calendar", "calendar")):
            src = write_file(self._td, f"f-{kind}.txt", f"{kind} content")
            pa.add_file(self.store, src, kind)
            self.assertTrue((self.store / sub / f"f-{kind}.txt").is_file())
        index = pa.load_index(self.store)
        self.assertEqual(len(index["items"]), 3)
        self.assertEqual({i["kind"] for i in index["items"]},
                         {"note", "mail", "calendar"})

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            pa.add_file(self.store, Path(self._td) / "nope.txt", "note")

    def test_cmd_add_missing_file_returns_1(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = pa.main(["--store", str(self.store), "add",
                            str(Path(self._td) / "nope.txt"), "--kind", "note"])
        self.assertEqual(code, 1)

    def test_duplicate_name_copied_with_suffix(self):
        src = write_file(self._td, "same.txt", "first")
        pa.add_file(self.store, src, "note")
        pa.add_file(self.store, src, "note")
        self.assertTrue((self.store / "notes" / "same-1.txt").is_file())

    def test_bom_stripped_on_read(self):
        src = write_file(self._td, "bom.txt", "\ufeffHello world")
        pa.add_file(self.store, src, "note")
        index = pa.load_index(self.store)
        self.assertNotIn("\ufeff", index["items"][0]["text"])
        self.assertIn("hello", index["items"][0]["terms"])


class TestScan(unittest.TestCase):
    def test_scan_imports_multiple_files(self):
        td = tempfile.mkdtemp()
        src_dir = Path(td) / "src"
        src_dir.mkdir()
        (src_dir / "a.txt").write_text("alpha beta", encoding="utf-8")
        (src_dir / "b.txt").write_text("gamma delta", encoding="utf-8")
        store = Path(td) / "inbox"
        items = pa.scan_dir(store, src_dir, "note")
        self.assertEqual(len(items), 2)
        self.assertEqual(len(pa.load_index(store)["items"]), 2)
        self.assertEqual(len(list((store / "notes").iterdir())), 2)
        shutil.rmtree(td, ignore_errors=True)

    def test_scan_missing_dir_raises(self):
        td = tempfile.mkdtemp()
        store = Path(td) / "inbox"
        with self.assertRaises(FileNotFoundError):
            pa.scan_dir(store, Path(td) / "missing", "note")
        shutil.rmtree(td, ignore_errors=True)


class TestSearch(unittest.TestCase):
    def test_tfidf_ranks_exact_match_first(self):
        td = tempfile.mkdtemp()
        store = Path(td) / "inbox"
        a = write_file(td, "a.txt", "python python python python python")
        b = write_file(td, "b.txt", "python is mentioned once here")
        pa.add_file(store, a, "note")
        pa.add_file(store, b, "note")
        results = pa.search_index(store, "python", k=5)
        self.assertEqual(results[0]["name"], "a.txt")
        self.assertGreater(results[0]["_score"], results[1]["_score"])
        shutil.rmtree(td, ignore_errors=True)

    def test_search_k_limit(self):
        td = tempfile.mkdtemp()
        store = Path(td) / "inbox"
        for i in range(4):
            pa.add_file(store, write_file(td, f"f{i}.txt", "shared keyword"),
                        "note")
        self.assertEqual(len(pa.search_index(store, "shared", k=2)), 2)
        self.assertEqual(len(pa.search_index(store, "shared", k=10)), 4)
        shutil.rmtree(td, ignore_errors=True)

    def test_search_no_matches(self):
        td = tempfile.mkdtemp()
        store = Path(td) / "inbox"
        pa.add_file(store, write_file(td, "a.txt", "nothing here"), "note")
        self.assertEqual(pa.search_index(store, "zzzzz", k=5), [])
        shutil.rmtree(td, ignore_errors=True)


class TestTokenize(unittest.TestCase):
    def test_strips_punctuation_and_lowercases(self):
        toks = pa.tokenize("Hello, WORLD!! foo-bar 123")
        self.assertEqual(toks["hello"], 1)
        self.assertEqual(toks["world"], 1)
        self.assertEqual(toks["foo"], 1)
        self.assertEqual(toks["bar"], 1)
        self.assertEqual(toks["123"], 1)
        self.assertNotIn(",", toks)

    def test_snippet_truncates(self):
        self.assertIn("...", pa.snippet("x" * 200, 120))
        self.assertEqual(pa.snippet("short text"), "short text")


class TestDigest(unittest.TestCase):
    def test_offline_fallback_grouped_summary(self):
        td = tempfile.mkdtemp()
        store = Path(td) / "inbox"
        now = datetime.datetime.now()
        for kind, name in (("note", "n.txt"), ("mail", "m.txt")):
            p = write_file(td, name, f"{kind} content body")
            set_mtime(p, now)
            pa.add_file(store, p, kind)
        orig = pa.build_router

        def _boom():
            raise RuntimeError("no llm")

        pa.build_router = _boom
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = pa.main(["--store", str(store), "digest", "--since", "24h"])
        finally:
            pa.build_router = orig
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("note (1)", out)
        self.assertIn("mail (1)", out)
        self.assertIn("n.txt", out)
        shutil.rmtree(td, ignore_errors=True)

    def test_digest_no_recent_items(self):
        td = tempfile.mkdtemp()
        store = Path(td) / "inbox"
        old = datetime.datetime.now() - datetime.timedelta(days=30)
        p = write_file(td, "old.txt", "stale")
        set_mtime(p, old)
        pa.add_file(store, p, "note")
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = pa.main(["--store", str(store), "digest", "--since", "24h"])
        self.assertEqual(code, 0)
        self.assertIn("no recent items", buf.getvalue())
        shutil.rmtree(td, ignore_errors=True)


class TestToday(unittest.TestCase):
    def test_filters_by_mtime(self):
        td = tempfile.mkdtemp()
        store = Path(td) / "inbox"
        today = datetime.datetime.now()
        old = datetime.datetime.now() - datetime.timedelta(days=2)
        a = write_file(td, "a.txt", "today item")
        set_mtime(a, today)
        b = write_file(td, "b.txt", "old item")
        set_mtime(b, old)
        pa.add_file(store, a, "note")
        pa.add_file(store, b, "mail")
        names = [it["name"] for it in pa.today_items(store)]
        self.assertIn("a.txt", names)
        self.assertNotIn("b.txt", names)
        shutil.rmtree(td, ignore_errors=True)


class TestStats(unittest.TestCase):
    def test_stats_counts(self):
        td = tempfile.mkdtemp()
        store = Path(td) / "inbox"
        pa.add_file(store, write_file(td, "n1.txt", "note one"), "note")
        pa.add_file(store, write_file(td, "n2.txt", "note two"), "note")
        pa.add_file(store, write_file(td, "m1.txt", "mail one"), "mail")
        s = pa.stats(store)
        self.assertEqual(s["total"], 3)
        self.assertEqual(s["counts"]["note"], 2)
        self.assertEqual(s["counts"]["mail"], 1)
        self.assertGreater(s["size"], 0)


class TestStoreResolution(unittest.TestCase):
    def test_flag_overrides_default(self):
        td = tempfile.mkdtemp()
        flag = Path(td) / "custom"
        self.assertEqual(str(pa.resolve_store(str(flag))), str(flag))
        shutil.rmtree(td, ignore_errors=True)

    def test_env_override(self):
        old = os.environ.get("INBOX_STORE")
        os.environ["INBOX_STORE"] = "C:/tmp/env-inbox"
        try:
            self.assertEqual(pa.default_store(), Path("C:/tmp/env-inbox"))
        finally:
            if old is None:
                del os.environ["INBOX_STORE"]
            else:
                os.environ["INBOX_STORE"] = old

    def test_parse_age(self):
        self.assertEqual(pa.parse_age("24h"), 86400)
        self.assertEqual(pa.parse_age("7d"), 7 * 86400)
        self.assertEqual(pa.parse_age("30m"), 1800)
        with self.assertRaises(ValueError):
            pa.parse_age("bogus")


if __name__ == "__main__":
    unittest.main()
