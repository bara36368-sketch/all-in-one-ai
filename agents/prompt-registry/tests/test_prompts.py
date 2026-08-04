import argparse
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from prompts import (
    cmd_add,
    cmd_diff,
    cmd_drift,
    cmd_get,
    cmd_history,
    cmd_list,
    cmd_rollback,
    cmd_verify,
    drift_check,
    entry_body_path,
    lcs_diff,
    load_meta,
    sha256_hex,
    verify_entry,
)


class PromptBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = str(Path(self.tmp.name) / "reg")
        self.ns = argparse.Namespace(registry=self.reg)

    def tearDown(self):
        self.tmp.cleanup()

    def _src(self, text, name="body.md"):
        p = Path(self.tmp.name) / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    def _add(self, name, text):
        return cmd_add(argparse.Namespace(registry=self.reg, name=name,
                                          file=self._src(text)))


class TestPromptRegistry(PromptBase):
    def test_add_new_versions_to_one(self):
        self.assertEqual(self._add("greet", "say hello"), 0)
        meta = load_meta(self.reg, "greet")
        self.assertEqual(meta["version"], 1)
        self.assertEqual(entry_body_path(self.reg, "greet").read_text(encoding="utf-8"), "say hello")

    def test_add_bumps_version(self):
        self._add("greet", "v1 body")
        self._add("greet", "v2 body")
        meta = load_meta(self.reg, "greet")
        self.assertEqual(meta["version"], 2)
        self.assertEqual(len(meta["history"]), 2)

    def test_get_returns_body_and_meta(self):
        self._add("greet", "hello world")
        self.assertEqual(cmd_get(argparse.Namespace(registry=self.reg, name="greet")), 0)

    def test_get_missing(self):
        self.assertNotEqual(cmd_get(argparse.Namespace(registry=self.reg, name="nope")), 0)

    def test_add_missing_file(self):
        self.assertNotEqual(cmd_add(argparse.Namespace(
            registry=self.reg, name="x", file=str(Path(self.tmp.name) / "missing.md"))), 0)

    def test_history_lists_versions(self):
        self._add("greet", "one")
        self._add("greet", "two")
        self.assertEqual(cmd_history(argparse.Namespace(registry=self.reg, name="greet")), 0)

    def test_list_shows_entries(self):
        self._add("alpha", "a")
        self._add("beta", "b")
        self.assertEqual(cmd_list(self.ns), 0)

    def test_lcs_diff_add_remove_lines(self):
        out = lcs_diff("line1\nline2\n", "line1\nline3\n")
        self.assertIn("-line2", out)
        self.assertIn("+line3", out)
        self.assertIn(" line1", out)

    def test_diff_subcommand(self):
        self._add("greet", "alpha\nbeta\n")
        self._add("greet", "alpha\ngamma\n")
        self.assertEqual(cmd_diff(argparse.Namespace(registry=self.reg, name="greet", old=1, new=None)), 0)
        self.assertEqual(cmd_diff(argparse.Namespace(registry=self.reg, name="greet", old=1, new=2)), 0)
        self.assertNotEqual(cmd_diff(argparse.Namespace(registry=self.reg, name="greet", old=9, new=None)), 0)

    def test_rollback_restores_and_bumps(self):
        self._add("greet", "v1")
        self._add("greet", "v2")
        self.assertEqual(cmd_rollback(argparse.Namespace(registry=self.reg, name="greet", version=1)), 0)
        meta = load_meta(self.reg, "greet")
        self.assertEqual(meta["version"], 3)
        self.assertEqual(entry_body_path(self.reg, "greet").read_text(encoding="utf-8"), "v1")
        self.assertEqual(len(meta["history"]), 3)

    def test_rollback_unknown_version(self):
        self._add("greet", "v1")
        self.assertNotEqual(cmd_rollback(argparse.Namespace(registry=self.reg, name="greet", version=7)), 0)

    def test_drift_flags_edited_body(self):
        self._add("greet", "original")
        p = entry_body_path(self.reg, "greet")
        p.write_text("tampered", encoding="utf-8")
        drifted = drift_check(self.reg)
        self.assertEqual([d[0] for d in drifted], ["greet"])
        self.assertNotEqual(cmd_drift(self.ns), 0)

    def test_drift_clean(self):
        self._add("greet", "original")
        self.assertEqual(cmd_drift(self.ns), 0)

    def test_verify_ok(self):
        self._add("greet", "original")
        ok, msg = verify_entry(self.reg, "greet")
        self.assertTrue(ok)
        self.assertEqual(cmd_verify(argparse.Namespace(registry=self.reg, name="greet")), 0)

    def test_verify_mismatch(self):
        self._add("greet", "original")
        entry_body_path(self.reg, "greet").write_text("changed", encoding="utf-8")
        ok, msg = verify_entry(self.reg, "greet")
        self.assertFalse(ok)
        self.assertIn("checksum mismatch", msg)
        self.assertNotEqual(cmd_verify(argparse.Namespace(registry=self.reg, name="greet")), 0)

    def test_verify_missing(self):
        self.assertNotEqual(cmd_verify(argparse.Namespace(registry=self.reg, name="ghost")), 0)

    def test_checksum_stability(self):
        self.assertEqual(sha256_hex("same"), sha256_hex("same"))
        self.assertNotEqual(sha256_hex("same"), sha256_hex("different"))


if __name__ == "__main__":
    unittest.main()
