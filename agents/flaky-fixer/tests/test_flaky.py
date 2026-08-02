import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from flaky import TestRun, parse_results, detect_framework, summarize


class TestTestRun(unittest.TestCase):
    def test_flaky(self):
        r = TestRun("a")
        r.add("pass"); r.add("pass"); r.add("fail")
        self.assertTrue(r.flaky)
        self.assertEqual(r.passes, 2)
        self.assertEqual(r.runs, 3)

    def test_always_pass_not_flaky(self):
        r = TestRun("b")
        r.add("pass"); r.add("pass")
        self.assertFalse(r.flaky)
        self.assertTrue(r.always_pass)

    def test_always_fail(self):
        r = TestRun("c")
        r.add("fail"); r.add("fail")
        self.assertTrue(r.always_fail)
        self.assertFalse(r.flaky)

    def test_flake_rate(self):
        r = TestRun("d")
        r.add("pass"); r.add("fail")
        self.assertAlmostEqual(r.flake_rate, 0.5)


class TestParsing(unittest.TestCase):
    def test_pytest(self):
        out = "PASSED tests/x.py::test_ok\nFAILED tests/x.py::test_bad\n"
        res = parse_results("pytest", out)
        self.assertIn("tests/x.py::test_ok", res)
        self.assertEqual(res["tests/x.py::test_ok"], ["pass"])
        self.assertEqual(res["tests/x.py::test_bad"], ["fail"])

    def test_pytest_inline(self):
        out = "tests/a.py::test_one PASSED\ntests/a.py::test_two FAILED\n"
        res = parse_results("pytest", out)
        self.assertEqual(res.get("tests/a.py::test_one"), ["pass"])
        self.assertEqual(res.get("tests/a.py::test_two"), ["fail"])

    def test_go_test(self):
        out = "--- PASS: TestAdd\n--- FAIL: TestSub\n"
        res = parse_results("go test", out)
        self.assertEqual(res.get("TestAdd"), ["pass"])
        self.assertEqual(res.get("TestSub"), ["fail"])

    def test_cargo_test(self):
        out = "test add_works ... ok\ntest sub_works ... FAILED\n"
        res = parse_results("cargo test", out)
        self.assertEqual(res.get("add_works"), ["pass"])
        self.assertEqual(res.get("sub_works"), ["fail"])

    def test_unknown_framework_command_fallback(self):
        res = parse_results("something weird", "noise\n")
        self.assertEqual(res, {})


class TestFramework(unittest.TestCase):
    def test_detect(self):
        self.assertEqual(detect_framework("pytest tests"), "pytest")
        self.assertEqual(detect_framework("go test ./..."), "go test")
        self.assertEqual(detect_framework("cargo test"), "cargo test")
        self.assertEqual(detect_framework("npm test"), "node")
        self.assertEqual(detect_framework("python -m unittest"), "unittest")

    def test_unittest_parse(self):
        out = ("test_stable (tests._demo_flaky.TestFlakyDemo) ... ok\n"
               "test_timing_flaky (tests._demo_flaky.TestFlakyDemo) ... FAIL\n")
        res = parse_results("python -m unittest", out)
        self.assertIn("test_stable (tests._demo_flaky.TestFlakyDemo)", res)
        self.assertEqual(res["test_stable (tests._demo_flaky.TestFlakyDemo)"], ["pass"])
        self.assertEqual(res["test_timing_flaky (tests._demo_flaky.TestFlakyDemo)"], ["fail"])


class TestSummarize(unittest.TestCase):
    def test_flaky_first(self):
        runs = {
            "good": TestRun("good"),
            "bad": TestRun("bad"),
        }
        runs["good"].add("pass"); runs["good"].add("pass")
        runs["bad"].add("pass"); runs["bad"].add("fail")
        lines = summarize(runs)
        self.assertIn("FLAKY  bad", lines[0])
        self.assertIn("pass 1/2", lines[0])

    def test_no_flaky(self):
        r = TestRun("ok")
        r.add("pass")
        self.assertEqual(summarize({"ok": r}), [])


if __name__ == "__main__":
    unittest.main()
