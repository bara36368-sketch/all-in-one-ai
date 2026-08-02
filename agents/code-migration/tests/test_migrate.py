import unittest
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from migrate import find_manifests, parse_deps, gather


class TestManifestDiscovery(unittest.TestCase):
    def test_finds_root_manifests(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "requirements.txt").write_text("requests==2.31\n", encoding="utf-8")
            (root / "package.json").write_text("{}\n", encoding="utf-8")
            found = find_manifests(str(root))
            names = [Path(f).name for f, _ in found]
            self.assertIn("requirements.txt", names)
            self.assertIn("package.json", names)

    def test_ignores_vendor_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "go.mod").write_text("module x\n", encoding="utf-8")
            venv = root / ".venv" / "lib" / "site-packages"
            venv.mkdir(parents=True)
            (venv / "requirements.txt").write_text("x\n", encoding="utf-8")
            found = find_manifests(str(root))
            paths = [f for f, _ in found]
            self.assertEqual(len(paths), 1)  # only the go.mod
            self.assertTrue(paths[0].endswith("go.mod"))


class TestParseDeps(unittest.TestCase):
    def test_requirements(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "requirements.txt"
            p.write_text("# comment\nrequests==2.31.0\nflask>=3.0\n-e .\n", encoding="utf-8")
            deps = parse_deps(str(p), "python")
            self.assertEqual(deps["requests"], {"op": "==", "version": "2.31.0"})
            self.assertEqual(deps["flask"], {"op": ">=", "version": "3.0"})
            self.assertNotIn("-e", deps)

    def test_generic(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "Cargo.toml"
            p.write_text('[dependencies]\nserde = "1.0"\ntokio = { version = "1.36" }\n', encoding="utf-8")
            deps = parse_deps(str(p), "rust")
            self.assertIn("serde", deps)
            self.assertIn("tokio", deps)

    def test_ignores_headers(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "pyproject.toml"
            p.write_text("[project]\nname = \"x\"\nrequires-python = \">=3.10\"\n", encoding="utf-8")
            deps = parse_deps(str(p), "python")
            self.assertNotIn("name", deps)
            self.assertNotIn("requires-python", deps)


class TestGather(unittest.TestCase):
    def test_gather_empty_dir(self):
        with tempfile.TemporaryDirectory() as td:
            info = gather(td)
            self.assertEqual(info, {})

    def test_gather_parses(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "requirements.txt").write_text("requests==2.31\n", encoding="utf-8")
            info = gather(str(root))
            self.assertIn(str(root / "requirements.txt"), info)
            lang, deps = info[str(root / "requirements.txt")]
            self.assertEqual(lang, "python")
            self.assertIn("requests", deps)


if __name__ == "__main__":
    unittest.main()
