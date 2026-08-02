import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import languages
from polyglot import build_router, read_file, ask, cmd_detect, cmd_doctor


class TestLanguages(unittest.TestCase):
    def test_detect_extensions(self):
        cases = {
            "a.py": "python", "b.pyw": "python",
            "c.ts": "typescript", "d.tsx": "typescript",
            "e.rs": "rust", "f.go": "go", "g.sql": "sql",
        }
        for path, expected in cases.items():
            self.assertEqual(languages.detect_by_extension(path), expected, path)

    def test_js_maps_to_typescript(self):
        self.assertEqual(languages.detect_by_extension("x.js"), "typescript")

    def test_unknown(self):
        self.assertIsNone(languages.detect_by_extension("x.txt"))

    def test_aliases(self):
        for alias, lang in [("py", "python"), ("ts", "typescript"),
                            ("rust", "rust"), ("golang", "go"), ("postgres", "sql")]:
            self.assertEqual(languages.detect_by_name(alias), lang, alias)

    def test_all_five_present(self):
        self.assertEqual(languages.list_languages(),
                         ["go", "python", "rust", "sql", "typescript"])

    def test_profiles_have_expertise(self):
        for lang in languages.list_languages():
            prof = languages.profile(lang)
            self.assertIn("tools", prof)
            self.assertIn("expertise", prof)
            self.assertGreaterEqual(len(prof["expertise"]), 5, lang)


class TestReadFile(unittest.TestCase):
    def test_read(self):
        tmp = Path(__file__).resolve().parent / "_tmp_read.txt"
        tmp.write_text("hello", encoding="utf-8")
        try:
            self.assertEqual(read_file(tmp), "hello")
        finally:
            tmp.unlink(missing_ok=True)


class TestEnvAndRouter(unittest.TestCase):
    def test_router_builds_without_crash(self):
        r = build_router()
        self.assertTrue(r.providers)
        self.assertTrue(any(p.name == "androidllm" for p in r.providers))

    def test_env_loader_never_raises(self):
        from shared.env import load_env, get
        env = load_env()
        self.assertIsInstance(env, dict)
        self.assertIsNone(get("DEFINITELY_NOT_A_REAL_KEY_XYZ", env=env))


if __name__ == "__main__":
    unittest.main()
