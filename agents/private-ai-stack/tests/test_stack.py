import argparse
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from stack import (
    COMPONENTS,
    cmd_check,
    cmd_init,
    cmd_plan,
    cmd_rag_add,
    cmd_status,
    compose_text,
    models_for_ram,
    models_text,
    plan_text,
)


class StackBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def _none_which(self, _name):
        return None


class TestPlan(StackBase):
    def test_plan_contents(self):
        out = plan_text(8080)
        for c in COMPONENTS:
            self.assertIn(c["name"], out)
            self.assertIn(c["image"], out)
            self.assertIn(c["volumes"][0].split(":")[0], out)
        self.assertIn("http://localhost:8080", out)

    def test_plan_custom_port(self):
        ns = argparse.Namespace(port=9090)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_plan(ns), 0)
        self.assertIn("9090", out.getvalue())

    def test_plan_lists_ports_and_volumes(self):
        out = plan_text(8080)
        self.assertIn("port=11434", out)
        self.assertIn("port=8080", out)
        self.assertIn("ollama:/root/.ollama", out)


class TestInit(StackBase):
    def _ns(self, **kw):
        base = dict(out_dir=str(self.dir), ram_gb=8, port=8080, force=False)
        base.update(kw)
        return argparse.Namespace(**base)

    def test_init_creates_all_files(self):
        self.assertEqual(cmd_init(self._ns()), 0)
        expected = ["docker-compose.yml", ".env.example", "models.txt",
                    "README.md", "scripts/start.sh", "scripts/start.ps1"]
        for rel in expected:
            self.assertTrue((self.dir / rel).is_file(), rel)

    def test_init_compose_has_services(self):
        cmd_init(self._ns())
        text = (self.dir / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("ollama/ollama:latest", text)
        self.assertIn("open-webui/open-webui:main", text)
        self.assertIn("11434:11434", text)

    def test_init_compose_custom_port(self):
        cmd_init(self._ns(port=9999))
        text = (self.dir / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("9999:8080", text)

    def test_init_refuses_overwrite_without_force(self):
        self.dir.mkdir(parents=True)
        (self.dir / "existing.txt").write_text("x", encoding="utf-8")
        self.assertNotEqual(cmd_init(self._ns()), 0)
        self.assertFalse((self.dir / "docker-compose.yml").exists())

    def test_init_force_overwrites(self):
        self.dir.mkdir(parents=True)
        (self.dir / "existing.txt").write_text("x", encoding="utf-8")
        self.assertEqual(cmd_init(self._ns(force=True)), 0)
        self.assertTrue((self.dir / "docker-compose.yml").is_file())

    def test_init_scripts_have_content(self):
        cmd_init(self._ns())
        sh = (self.dir / "scripts" / "start.sh").read_text(encoding="utf-8")
        ps1 = (self.dir / "scripts" / "start.ps1").read_text(encoding="utf-8")
        self.assertIn("docker compose up -d", sh)
        self.assertIn("docker compose up -d", ps1)


class TestModels(StackBase):
    def test_models_by_ram_tier(self):
        small = models_for_ram(4)
        big = models_for_ram(32)
        self.assertNotIn("qwen3:14b", small)
        self.assertIn("qwen3:14b", big)

    def test_models_text_contains_names(self):
        text = models_text(8)
        self.assertIn("llama3.2:3b", text)

    def test_models_text_lists_pull_hint(self):
        self.assertIn("ollama pull", models_text(4))


class TestCheckStatus(StackBase):
    def test_check_all_found(self):
        def which(name):
            return f"/usr/bin/{name}"

        ns = argparse.Namespace()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_check(ns, which_fn=which), 0)
        self.assertIn("docker          found", out.getvalue())
        self.assertIn("ollama          found", out.getvalue())

    def test_check_all_missing(self):
        ns = argparse.Namespace()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_check(ns, which_fn=self._none_which), 0)
        self.assertIn("not found", out.getvalue())

    def test_check_compose_binary(self):
        def which(name):
            if name == "docker-compose":
                return "/usr/bin/docker-compose"
            return None

        ns = argparse.Namespace()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_check(ns, which_fn=which), 0)
        self.assertIn("docker-compose  found", out.getvalue())

    def test_status_docker_missing(self):
        ns = argparse.Namespace()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_status(ns, which_fn=self._none_which), 1)
        self.assertIn("docker not found", out.getvalue())


class TestRagAdd(StackBase):
    def test_rag_add_stages_doc(self):
        doc = Path(self.tmp.name) / "policy.pdf.txt"
        doc.write_text("contents", encoding="utf-8")
        ns = argparse.Namespace(doc=str(doc), out_dir=str(self.dir))
        self.assertEqual(cmd_rag_add(ns), 0)
        staged = self.dir / "policy.pdf.txt"
        self.assertTrue(staged.is_file())
        self.assertEqual(staged.read_text(encoding="utf-8"), "contents")

    def test_rag_add_default_outdir(self):
        doc = Path(self.tmp.name) / "note.md"
        doc.write_text("hello", encoding="utf-8")
        old_cwd = Path.cwd()
        try:
            import os
            os.chdir(self.tmp.name)
            self.assertEqual(cmd_rag_add(argparse.Namespace(doc=str(doc), out_dir=None)), 0)
            self.assertTrue((Path.cwd() / "rag" / "note.md").is_file())
        finally:
            import os
            os.chdir(old_cwd)

    def test_rag_add_missing_doc(self):
        ns = argparse.Namespace(doc=str(Path(self.tmp.name) / "nope.md"), out_dir=str(self.dir))
        self.assertNotEqual(cmd_rag_add(ns), 0)


if __name__ == "__main__":
    unittest.main()
