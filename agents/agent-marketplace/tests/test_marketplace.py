import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from marketplace import (
    VERSION_RE,
    cmd_add,
    cmd_init,
    cmd_list,
    cmd_remove,
    cmd_search,
    cmd_show,
    cmd_validate,
    load_registry,
    resolve_registry,
    save_registry,
    search_cards,
    validate_card,
)

VALID = {
    "name": "git-wizard",
    "description": "Reviews git history and writes clean commit messages.",
    "category": "dev-tooling",
    "tags": ["git", "review"],
    "commands": ["gitscan review", "gitscan log"],
    "version": "1.0",
    "author": "aria",
    "repo": "https://example.com/git-wizard",
}


class RegistryBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = Path(self.tmp.name) / "reg"
        self.args = argparse.Namespace(registry=str(self.reg))

    def tearDown(self):
        self.tmp.cleanup()

    def _card(self, name="git-wizard"):
        card = dict(VALID)
        card["name"] = name
        p = Path(self.tmp.name) / f"{name}.json"
        p.write_text(json.dumps(card), encoding="utf-8")
        return p


class TestRegistryCore(RegistryBase):
    def test_init_creates_index(self):
        self.assertEqual(cmd_init(self.args), 0)
        idx = self.reg / "index.json"
        self.assertTrue(idx.is_file())
        data = load_registry(self.reg)
        self.assertEqual(data["cards"], {})

    def test_add_then_list(self):
        cmd_init(self.args)
        card_path = self._card()
        self.assertEqual(cmd_add(argparse.Namespace(registry=str(self.reg), card=str(card_path))), 0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_list(self.args), 0)
        self.assertIn("git-wizard", out.getvalue())

    def test_duplicate_name_errors(self):
        cmd_init(self.args)
        card_path = self._card()
        ns = argparse.Namespace(registry=str(self.reg), card=str(card_path))
        self.assertEqual(cmd_add(ns), 0)
        self.assertNotEqual(cmd_add(ns), 0)

    def test_add_missing_field(self):
        cmd_init(self.args)
        bad = dict(VALID)
        del bad["description"]
        p = Path(self.tmp.name) / "bad.json"
        p.write_text(json.dumps(bad), encoding="utf-8")
        ns = argparse.Namespace(registry=str(self.reg), card=str(p))
        self.assertNotEqual(cmd_add(ns), 0)
        data = load_registry(self.reg)
        self.assertEqual(data["cards"], {})

    def test_add_bad_version(self):
        cmd_init(self.args)
        bad = dict(VALID)
        bad["version"] = "1"
        p = Path(self.tmp.name) / "badver.json"
        p.write_text(json.dumps(bad), encoding="utf-8")
        ns = argparse.Namespace(registry=str(self.reg), card=str(p))
        self.assertNotEqual(cmd_add(ns), 0)

    def test_validate_card_ok_and_bad(self):
        self.assertEqual(validate_card(dict(VALID)), [])
        errors = validate_card({"name": "x", "version": "1.0"})
        self.assertTrue(any("description" in e for e in errors))
        errors = validate_card({"name": "x", "description": "y", "version": "abc"})
        self.assertTrue(any("version" in e for e in errors))

    def test_version_regex(self):
        self.assertTrue(VERSION_RE.fullmatch("1.0"))
        self.assertTrue(VERSION_RE.fullmatch("1.0.3"))
        self.assertFalse(VERSION_RE.fullmatch("1"))
        self.assertFalse(VERSION_RE.fullmatch("1.0.3.4"))
        self.assertFalse(VERSION_RE.fullmatch("v1.0"))

    def test_search_finds_by_description_and_tag(self):
        cards = [
            dict(VALID, name="a", description="quantum tokenizer"),
            dict(VALID, name="b", description="sql profiler", tags=["database"]),
        ]
        results = search_cards(cards, "quantum")
        self.assertEqual([c["name"] for c in results], ["a"])
        results = search_cards(cards, "database")
        self.assertEqual([c["name"] for c in results], ["b"])
        self.assertEqual(search_cards(cards, "zzz"), [])

    def test_remove_deletes(self):
        cmd_init(self.args)
        card_path = self._card()
        cmd_add(argparse.Namespace(registry=str(self.reg), card=str(card_path)))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_remove(argparse.Namespace(registry=str(self.reg), name="git-wizard")), 0)
        data = load_registry(self.reg)
        self.assertNotIn("git-wizard", data["cards"])

    def test_remove_missing_errors(self):
        cmd_init(self.args)
        self.assertNotEqual(cmd_remove(argparse.Namespace(registry=str(self.reg), name="nope")), 0)

    def test_show_returns_card(self):
        cmd_init(self.args)
        card_path = self._card()
        cmd_add(argparse.Namespace(registry=str(self.reg), card=str(card_path)))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_show(argparse.Namespace(registry=str(self.reg), name="git-wizard")), 0)
        shown = json.loads(out.getvalue())
        self.assertEqual(shown["name"], "git-wizard")
        self.assertEqual(shown["version"], "1.0")

    def test_list_json_parseable(self):
        cmd_init(self.args)
        card_path = self._card()
        cmd_add(argparse.Namespace(registry=str(self.reg), card=str(card_path)))
        out = io.StringIO()
        ns = argparse.Namespace(registry=str(self.reg), category=None, tag=None, json=True)
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_list(ns), 0)
        cards = json.loads(out.getvalue())
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["name"], "git-wizard")

    def test_list_filters_by_category_and_tag(self):
        cmd_init(self.args)
        p1 = self._card("first")
        cmd_add(argparse.Namespace(registry=str(self.reg), card=str(p1)))
        second = dict(VALID, name="second", category="ai", tags=["rag"])
        p2 = Path(self.tmp.name) / "second.json"
        p2.write_text(json.dumps(second), encoding="utf-8")
        cmd_add(argparse.Namespace(registry=str(self.reg), card=str(p2)))
        out = io.StringIO()
        ns = argparse.Namespace(registry=str(self.reg), category="ai", tag=None, json=True)
        with contextlib.redirect_stdout(out):
            cmd_list(ns)
        self.assertEqual([c["name"] for c in json.loads(out.getvalue())], ["second"])
        out = io.StringIO()
        ns = argparse.Namespace(registry=str(self.reg), category=None, tag="GIT", json=True)
        with contextlib.redirect_stdout(out):
            cmd_list(ns)
        self.assertEqual([c["name"] for c in json.loads(out.getvalue())], ["first"])

    def test_validate_subcommand(self):
        good = self._card("goodone")
        self.assertEqual(cmd_validate(argparse.Namespace(card=str(good))), 0)
        bad = dict(VALID, name="badone", version="nope")
        p = Path(self.tmp.name) / "badone.json"
        p.write_text(json.dumps(bad), encoding="utf-8")
        self.assertNotEqual(cmd_validate(argparse.Namespace(card=str(p))), 0)

    def test_save_load_roundtrip(self):
        data = {"version": 1, "cards": {"a": {"name": "a"}}}
        save_registry(self.reg, data)
        self.assertEqual(load_registry(self.reg)["cards"]["a"]["name"], "a")

    def test_env_registry(self):
        env_path = str(Path(self.tmp.name) / "env-reg")
        os.environ["AGENT_REGISTRY"] = env_path
        try:
            self.assertEqual(str(resolve_registry(None)), env_path)
        finally:
            del os.environ["AGENT_REGISTRY"]

    def test_flag_beats_env(self):
        os.environ["AGENT_REGISTRY"] = str(Path(self.tmp.name) / "env-reg")
        try:
            flag = str(Path(self.tmp.name) / "flag-reg")
            self.assertEqual(str(resolve_registry(flag)), flag)
        finally:
            del os.environ["AGENT_REGISTRY"]


if __name__ == "__main__":
    unittest.main()
