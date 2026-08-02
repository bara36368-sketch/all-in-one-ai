import tempfile
import unittest
from pathlib import Path

sys_path_setup = None


def _write_sample():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    d = tempfile.mkdtemp()
    p = Path(d) / "sample.py"
    p.write_text(SAMPLE, encoding="utf-8")
    return p, d


SAMPLE = '''
def sum_list(nums):
    total = 0
    for n in nums:
        total += n
    return total


def fibonacci(n):
    if n <= 1:
        return n
    return fibonacci(n - 1) + fibonacci(n - 2)


def greet(name):
    return f"hello {name}"


def heavy_loop(x):
    while x > 0:
        x = x // 2
    return x
'''

from pyrust import analyze_module, format_hotspots


class TestAnalyze(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path, cls.dir = _write_sample()

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_finds_functions(self):
        funcs = analyze_module(self.path)
        self.assertIn("sum_list", funcs)
        self.assertIn("fibonacci", funcs)
        self.assertIn("greet", funcs)
        self.assertIn("heavy_loop", funcs)

    def test_loop_scores_higher(self):
        funcs = analyze_module(self.path)
        self.assertGreater(funcs["sum_list"]["score"], funcs["greet"]["score"])

    def test_recursion_flagged(self):
        funcs = analyze_module(self.path)
        self.assertGreater(funcs["fibonacci"]["score"], funcs["greet"]["score"])

    def test_loc(self):
        funcs = analyze_module(self.path)
        self.assertGreater(funcs["sum_list"]["loc"], 3)

    def test_format_hotspots(self):
        funcs = analyze_module(self.path)
        out = format_hotspots(funcs, top=3)
        self.assertIn("score=", out)
        self.assertIn("fibonacci", out)

    def test_empty_file(self):
        d = tempfile.mkdtemp()
        try:
            p = Path(d) / "empty.py"
            p.write_text("", encoding="utf-8")
            self.assertEqual(analyze_module(str(p)), {})
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
