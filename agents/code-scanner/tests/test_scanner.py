import unittest
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scanner import (SEVERITY_RANK, scan_text, filter_severity,
                     collect_findings, format_report, report_json)


class TestPatternDetection(unittest.TestCase):
    def test_sql_concat_detected(self):
        findings = scan_text('cursor.execute("SELECT * FROM users WHERE id = " + uid)')
        names = [f["pattern"] for f in findings]
        self.assertIn("sql-concat", names)

    def test_sql_parametrized_not_detected(self):
        findings = scan_text('cursor.execute("SELECT * FROM users WHERE id = ?", (uid,))')
        self.assertNotIn("sql-concat", [f["pattern"] for f in findings])

    def test_eval_detected(self):
        findings = scan_text("result = eval(user_code)")
        self.assertIn("eval-exec", [f["pattern"] for f in findings])

    def test_pickle_and_yaml_detected(self):
        findings = scan_text("data = pickle.loads(payload)\ncfg = yaml.load(raw)")
        names = [f["pattern"] for f in findings]
        self.assertIn("pickle-loads", names)
        self.assertIn("yaml-load", names)

    def test_secret_detected(self):
        findings = scan_text('api_key = "sk-1234567890abcdef"')
        self.assertIn("hardcoded-secret", [f["pattern"] for f in findings])

    def test_no_match(self):
        findings = scan_text("def add(a, b):\n    return a + b\n")
        self.assertEqual(findings, [])

    def test_lang_scoped_patterns(self):
        js = scan_text("el.innerHTML = data", langs=("js",))
        self.assertIn("xss-innerhtml", [f["pattern"] for f in js])
        py = scan_text("el.innerHTML = data", langs=("py",))
        self.assertNotIn("xss-innerhtml", [f["pattern"] for f in py])


class TestSeverity(unittest.TestCase):
    def test_ranking_order(self):
        self.assertGreater(SEVERITY_RANK["critical"], SEVERITY_RANK["high"])
        self.assertGreater(SEVERITY_RANK["high"], SEVERITY_RANK["medium"])
        self.assertGreater(SEVERITY_RANK["medium"], SEVERITY_RANK["low"])

    def test_filter_high_keeps_critical_and_high(self):
        findings = [
            {"severity": "critical", "pattern": "a"},
            {"severity": "high", "pattern": "b"},
            {"severity": "medium", "pattern": "c"},
            {"severity": "low", "pattern": "d"},
        ]
        kept = filter_severity(findings, "high")
        self.assertEqual([f["pattern"] for f in kept], ["a", "b"])

    def test_filter_default_shows_all(self):
        findings = [{"severity": "low", "pattern": "d"}]
        self.assertEqual(filter_severity(findings), findings)


class TestReporting(unittest.TestCase):
    def test_report_json_shape(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "app.py"
            p.write_text('query = "SELECT * FROM t WHERE id = " + uid\n', encoding="utf-8")
            report = report_json(str(p), "low")
            self.assertIn("path", report)
            self.assertIn("total", report)
            self.assertIn("by_severity", report)
            self.assertGreaterEqual(report["total"], 1)
            for key in ("critical", "high", "medium", "low"):
                self.assertIn(key, report["by_severity"])
            self.assertEqual(report["findings"][0]["severity"], "critical")

    def test_format_report_text(self):
        f = [{"file": "a.py", "line": 3, "pattern": "os-system", "severity": "high",
              "message": "m", "fix": "f"}]
        out = format_report(f)
        self.assertIn("[HIGH] a.py:3", out)
        self.assertIn("FIX: f", out)

    def test_collect_findings_skips_non_scanned_exts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "app.py").write_text("eval(x)\n", encoding="utf-8")
            (root / "notes.txt").write_text("eval(x)\n", encoding="utf-8")
            findings = collect_findings(td)
            self.assertTrue(all(str(f["file"]).endswith(".py") for f in findings))


if __name__ == "__main__":
    unittest.main()
