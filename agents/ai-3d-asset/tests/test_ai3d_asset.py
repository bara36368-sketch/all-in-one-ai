import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ai3d_asset as a3


def run_cli(args):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = a3.main(args)
    return code, out.getvalue(), err.getvalue()


class TestCheck(unittest.TestCase):
    def test_detect_injected(self):
        tools = a3.detect(which_fn=lambda n: "C:/bin/blender.exe" if n == "blender" else None,
                          import_fn=lambda n: n == "trimesh")
        self.assertEqual(tools["blender"], "C:/bin/blender.exe")
        self.assertTrue(tools["trimesh"])
        self.assertFalse(tools["pymeshlab"])
        self.assertFalse(tools["xatlas"])
        self.assertIsNone(tools["imagegen"])

    def test_detect_missing_blender_not_fatal(self):
        tools = a3.detect(which_fn=lambda n: None, import_fn=lambda n: False)
        self.assertIsNone(tools["blender"])
        self.assertFalse(tools["trimesh"])
        self.assertFalse(tools["xatlas"])

    def test_detect_imagegen_cli(self):
        tools = a3.detect(which_fn=lambda n: "C:/bin/comfy.exe" if n == "comfy" else None,
                          import_fn=lambda n: False)
        self.assertIn("comfy", tools["imagegen"])

    def test_check_command_runs(self):
        code, out, err = run_cli(["check"])
        self.assertEqual(code, 0)
        self.assertIn("blender", out)


class TestSlugify(unittest.TestCase):
    def test_basic_slug(self):
        self.assertEqual(a3.slugify("Cute Low-Poly Cat!"), "cute-low-poly-cat")

    def test_empty_slug(self):
        self.assertEqual(a3.slugify("   "), "asset")

    def test_unicode_dropped(self):
        self.assertEqual(a3.slugify("Cat \U0001F408 figure"), "cat-figure")


class TestTemplatePrompt(unittest.TestCase):
    def test_template_sections(self):
        p = a3.template_prompt("vase")
        for section in ("Subject", "Style", "Materials", "Lighting", "Camera",
                        "Suggested tool"):
            self.assertIn(section, p)
        self.assertIn("vase", p)


class TestPromptCmd(unittest.TestCase):
    def test_prompt_template_fallback_on_llm_failure(self):
        def boom():
            raise RuntimeError("no llm")

        orig = a3.build_router
        a3.build_router = boom
        try:
            with tempfile.TemporaryDirectory() as d:
                code, out, err = run_cli(["prompt", "vase", "--out-dir", d])
                self.assertEqual(code, 0)
                f = Path(d) / "vase.prompt.md"
                self.assertTrue(f.exists())
                content = f.read_text(encoding="utf-8")
                self.assertIn("Suggested tool", content)
                self.assertIn("vase", content)
                self.assertIn("template", err)
        finally:
            a3.build_router = orig


class TestPlanCmd(unittest.TestCase):
    def test_plan_writes_blender_scripts(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_cli(["plan", "low poly cat", "--out-dir", d])
            self.assertEqual(code, 0)
            retopo = Path(d) / "retopo.py"
            export = Path(d) / "export.py"
            self.assertTrue(retopo.exists())
            self.assertTrue(export.exists())
            self.assertIn("decimate", retopo.read_text(encoding="utf-8"))
            self.assertIn("glb", retopo.read_text(encoding="utf-8"))
            exp = export.read_text(encoding="utf-8")
            self.assertIn("export", exp)
            self.assertIn("glb", exp)
            self.assertIn("blender", out)

    def test_plan_default_out_dir_uses_slug(self):
        tc = a3.build_toolchain("Low Poly Cat")
        self.assertEqual(tc["out_dir"].name, "low-poly-cat_3d")
        self.assertEqual(tc["slug"], "low-poly-cat")


class TestScaffoldCmd(unittest.TestCase):
    def test_scaffold_creates_all_files(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_cli(["scaffold", d])
            self.assertEqual(code, 0)
            for name in ("retopo.py", "export.py", "bake.py", "README.md"):
                self.assertTrue((Path(d) / name).exists(), name)

    def test_scaffold_independent_of_installed_tools(self):
        orig = a3.detect
        a3.detect = lambda **kw: {"blender": None, "trimesh": False,
                                  "pymeshlab": False, "xatlas": False, "imagegen": None}
        try:
            with tempfile.TemporaryDirectory() as d:
                code, out, err = run_cli(["scaffold", d])
                self.assertEqual(code, 0)
                self.assertTrue((Path(d) / "export.py").exists())
        finally:
            a3.detect = orig

    def test_scaffold_readme_documents_pipeline(self):
        with tempfile.TemporaryDirectory() as d:
            run_cli(["scaffold", d])
            readme = (Path(d) / "README.md").read_text(encoding="utf-8")
            self.assertIn("retopo.py", readme)
            self.assertIn("export.py", readme)
            self.assertIn("blender", readme)


if __name__ == "__main__":
    unittest.main()
