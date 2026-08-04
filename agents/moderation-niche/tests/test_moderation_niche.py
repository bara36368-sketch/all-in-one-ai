import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import moderation_niche as mn


def make_rules(text_rules):
    return {"version": 1, "categories": text_rules}


class TestScoring(unittest.TestCase):
    def test_sums_weights_per_matched_pattern(self):
        rules = make_rules({"spam": [
            {"pattern": r"\bcheap\b", "weight": 2},
            {"pattern": r"\bbuy\b", "weight": 1},
        ]})
        scored = mn.score_text("cheap cheap buy", rules)
        self.assertEqual(scored["spam"]["score"], 3)
        self.assertEqual(mn.total_score(scored), 3)

    def test_finds_positions(self):
        rules = make_rules({"spam": [{"pattern": r"\bclick\b", "weight": 1}]})
        scored = mn.score_text("click here, then click again", rules)
        m = scored["spam"]["matches"][0]
        self.assertEqual(m["positions"], [0, 17])
        self.assertEqual(m["pattern"], r"\bclick\b")

    def test_case_insensitive(self):
        rules = make_rules({"spam": [{"pattern": r"\bbuy\b", "weight": 2}]})
        scored = mn.score_text("BUY NOW and Buy it", rules)
        self.assertEqual(scored["spam"]["score"], 2)

    def test_personal_info_regex(self):
        rules = make_rules({"personal-info": [
            {"pattern": r"\b\d{3}-\d{2}-\d{4}\b", "weight": 3},
        ]})
        scored = mn.score_text("ssn is 123-45-6789 thanks", rules)
        self.assertEqual(scored["personal-info"]["score"], 3)


class TestVerdict(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(mn.verdict_for(0), "PASS")
        self.assertEqual(mn.verdict_for(0.5), "PASS")
        self.assertEqual(mn.verdict_for(1), "WARN")
        self.assertEqual(mn.verdict_for(2.5), "WARN")
        self.assertEqual(mn.verdict_for(3), "FLAG")
        self.assertEqual(mn.verdict_for(9), "FLAG")


class TestCheck(unittest.TestCase):
    def test_check_result_shape(self):
        rules = make_rules({"spam": [{"pattern": r"\bbuy now\b", "weight": 2}]})
        r = mn.check_text("buy now", rules)
        self.assertEqual(r["verdict"], "WARN")
        self.assertEqual(r["total"], 2)
        self.assertIn("text", r)
        self.assertIn("categories", r)
        self.assertIn("matches", r)
        self.assertEqual(r["categories"]["spam"]["score"], 2)
        self.assertEqual(r["matches"][0]["category"], "spam")

    def test_empty_text_passes(self):
        rules = make_rules({"spam": [{"pattern": r"\bbuy\b", "weight": 2}]})
        r = mn.check_text("", rules)
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(r["total"], 0)
        self.assertEqual(r["matches"], [])

    def test_flag_verdict_for_three_or_more(self):
        rules = make_rules({"spam": [
            {"pattern": r"\bbuy now\b", "weight": 2},
            {"pattern": r"\bfree money\b", "weight": 2},
        ]})
        r = mn.check_text("buy now free money", rules)
        self.assertEqual(r["verdict"], "FLAG")
        self.assertEqual(r["total"], 4)


class TestSeed(unittest.TestCase):
    def test_seed_writes_valid_rules(self):
        td = tempfile.mkdtemp()
        path = Path(td) / "rules.json"
        self.assertTrue(mn.seed_rules(path))
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(data["categories"]), set(mn.CATEGORIES))
        for cat in data["categories"]:
            for entry in data["categories"][cat]:
                self.assertIn("pattern", entry)
                self.assertIn("weight", entry)
        shutil.rmtree(td, ignore_errors=True)

    def test_seed_does_not_overwrite(self):
        td = tempfile.mkdtemp()
        path = Path(td) / "rules.json"
        path.write_text("{}", encoding="utf-8")
        self.assertFalse(mn.seed_rules(path))
        shutil.rmtree(td, ignore_errors=True)


class TestTrain(unittest.TestCase):
    def test_train_add_persists(self):
        td = tempfile.mkdtemp()
        path = Path(td) / "rules.json"
        mn.seed_rules(path)
        rules = mn.load_rules(path)
        self.assertTrue(mn.train_add(rules, "spam", r"\bfree bitcoin\b", 3))
        mn.save_rules(path, rules)
        rules2 = mn.load_rules(path)
        self.assertTrue(any(e["pattern"] == r"\bfree bitcoin\b" and e["weight"] == 3
                            for e in rules2["categories"]["spam"]))
        shutil.rmtree(td, ignore_errors=True)

    def test_train_update_existing_rule(self):
        td = tempfile.mkdtemp()
        path = Path(td) / "rules.json"
        mn.seed_rules(path)
        rules = mn.load_rules(path)
        self.assertFalse(mn.train_add(rules, "spam", r"\bbuy now\b", 5))
        self.assertEqual(next(e for e in rules["categories"]["spam"]
                              if e["pattern"] == r"\bbuy now\b")["weight"], 5)
        shutil.rmtree(td, ignore_errors=True)

    def test_train_remove_persists(self):
        td = tempfile.mkdtemp()
        path = Path(td) / "rules.json"
        mn.seed_rules(path)
        rules = mn.load_rules(path)
        removed = mn.train_remove(rules, r"\bbuy now\b")
        self.assertGreaterEqual(removed, 1)
        mn.save_rules(path, rules)
        rules2 = mn.load_rules(path)
        self.assertFalse(any(e["pattern"] == r"\bbuy now\b"
                             for cat in rules2["categories"].values()
                             for e in cat))
        shutil.rmtree(td, ignore_errors=True)


class TestScan(unittest.TestCase):
    def test_scan_counts_per_file(self):
        td = tempfile.mkdtemp()
        rules_path = Path(td) / "rules.json"
        mn.seed_rules(rules_path)
        src = Path(td) / "msgs"
        src.mkdir()
        (src / "ok.txt").write_text("hello everyone", encoding="utf-8")
        (src / "spam.txt").write_text("buy now free money limited offer", encoding="utf-8")
        (src / "other.md").write_text("buy now but wrong extension", encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = mn.main(["--rules", str(rules_path), "scan", str(src), "--ext", "txt"])
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("ok.txt", out)
        self.assertIn("spam.txt", out)
        self.assertNotIn("other.md", out)
        self.assertIn("scanned 2 file(s)", out)
        self.assertIn("FLAG: 1", out)
        shutil.rmtree(td, ignore_errors=True)

    def test_scan_missing_dir_returns_1(self):
        td = tempfile.mkdtemp()
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = mn.main(["--rules", str(Path(td) / "rules.json"), "scan",
                            str(Path(td) / "missing"), "--ext", "txt"])
        self.assertEqual(code, 1)
        shutil.rmtree(td, ignore_errors=True)


class TestJudge(unittest.TestCase):
    def test_llm_failure_fallback(self):
        td = tempfile.mkdtemp()
        rules_path = Path(td) / "rules.json"
        mn.save_rules(rules_path, make_rules(
            {"spam": [{"pattern": r"\bbuy now\b", "weight": 2}]}))
        orig = mn.build_router

        def _boom():
            raise RuntimeError("offline")

        mn.build_router = _boom
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = mn.main(["--rules", str(rules_path), "judge", "buy now please"])
        finally:
            mn.build_router = orig
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("LLM unavailable", out)
        self.assertIn("verdict: WARN", out)
        shutil.rmtree(td, ignore_errors=True)


class TestAction(unittest.TestCase):
    def test_action_mapping(self):
        self.assertEqual(mn.action_for("PASS")["action"], "approve")
        self.assertEqual(mn.action_for("WARN")["action"], "hold")
        self.assertEqual(mn.action_for("FLAG")["action"], "delete")

    def test_action_apply_stub(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = mn.main(["action", "FLAG", "--apply"])
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("applied: delete", out)
        self.assertIn("stub", out)

    def test_action_unknown_verdict(self):
        with self.assertRaises(ValueError):
            mn.action_for("BOGUS")


class TestLoadRules(unittest.TestCase):
    def test_missing_rules_empty(self):
        td = tempfile.mkdtemp()
        rules = mn.load_rules(Path(td) / "nope.json")
        self.assertEqual(rules["categories"], {})
        shutil.rmtree(td, ignore_errors=True)

    def test_corrupt_rules_recovery(self):
        td = tempfile.mkdtemp()
        p = Path(td) / "rules.json"
        p.write_text("{bad json", encoding="utf-8")
        rules = mn.load_rules(p)
        self.assertEqual(rules["categories"], {})
        shutil.rmtree(td, ignore_errors=True)

    def test_bad_regex_skipped(self):
        rules = make_rules({"spam": [{"pattern": "[unclosed", "weight": 2}]})
        scored = mn.score_text("anything", rules)
        self.assertEqual(scored["spam"]["score"], 0)
        self.assertEqual(scored["spam"]["matches"], [])


class TestRulesResolution(unittest.TestCase):
    def test_flag_overrides_default(self):
        td = tempfile.mkdtemp()
        flag = Path(td) / "custom.json"
        self.assertEqual(str(mn.resolve_rules(str(flag))), str(flag))
        shutil.rmtree(td, ignore_errors=True)

    def test_env_override(self):
        old = os.environ.get("MOD_RULES")
        os.environ["MOD_RULES"] = "C:/tmp/mods/rules.json"
        try:
            self.assertEqual(mn.default_rules_path(), Path("C:/tmp/mods/rules.json"))
        finally:
            if old is None:
                del os.environ["MOD_RULES"]
            else:
                os.environ["MOD_RULES"] = old


class TestCli(unittest.TestCase):
    def test_check_output(self):
        td = tempfile.mkdtemp()
        rules_path = Path(td) / "rules.json"
        mn.save_rules(rules_path, make_rules(
            {"spam": [{"pattern": r"\bbuy now\b", "weight": 2}]}))
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = mn.main(["--rules", str(rules_path), "check", "buy now please"])
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("verdict: WARN", out)
        self.assertIn("spam: 2", out)
        self.assertIn("matches:", out)
        shutil.rmtree(td, ignore_errors=True)

    def test_json_flag(self):
        td = tempfile.mkdtemp()
        rules_path = Path(td) / "rules.json"
        mn.save_rules(rules_path, make_rules(
            {"spam": [{"pattern": r"\bbuy now\b", "weight": 2}]}))
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = mn.main(["--rules", str(rules_path), "check", "buy now", "--json"])
        out = buf.getvalue()
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["verdict"], "WARN")
        self.assertEqual(data["total"], 2)
        self.assertIn("text", data)
        shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
