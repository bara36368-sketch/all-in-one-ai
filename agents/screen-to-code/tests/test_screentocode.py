import base64
import unittest
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from screentocode import (LANG_EXT, data_uri, build_image_message, build_spec_prompt,
                          extract_code_and_spec)


class TestDataUri(unittest.TestCase):
    def test_tiny_png_blob(self):
        blob = b"\x89PNG\r\n\x1a\n" + b"tiny"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mock.png"
            p.write_bytes(blob)
            uri = data_uri(str(p))
        self.assertTrue(uri.startswith("data:image/png;base64,"))
        self.assertEqual(uri, "data:image/png;base64," + base64.b64encode(blob).decode("ascii"))

    def test_missing_file_raises(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(FileNotFoundError):
                data_uri(str(Path(td) / "nope.png"))


class TestMessageBuilder(unittest.TestCase):
    def test_shape(self):
        messages = build_image_message("prompt text", "data:image/png;base64,AAAA")
        self.assertEqual(len(messages), 1)
        content = messages[0]["content"]
        self.assertEqual(content[0]["type"], "text")
        self.assertEqual(content[0]["text"], "prompt text")
        self.assertEqual(content[1]["type"], "image_url")
        self.assertEqual(content[1]["image_url"]["url"], "data:image/png;base64,AAAA")
        self.assertEqual(messages[0]["role"], "user")

    def test_spec_prompt_mentions_fenced_block(self):
        prompt = build_spec_prompt("react")
        self.assertIn("React", prompt)
        self.assertIn("fenced code block", prompt)


class TestExtMapping(unittest.TestCase):
    def test_lang_ext(self):
        self.assertEqual(LANG_EXT["python"], ".py")
        self.assertEqual(LANG_EXT["html"], ".html")
        self.assertEqual(LANG_EXT["react"], ".jsx")
        self.assertEqual(LANG_EXT["flutter"], ".dart")


class TestExtract(unittest.TestCase):
    def test_fenced_code_and_spec(self):
        text = ("Here is the code:\n```python\nprint('hi')\n```\n\n"
                "- single button\n- state: none")
        code, spec = extract_code_and_spec(text)
        self.assertEqual(code, "print('hi')")
        self.assertIn("single button", spec)

    def test_no_fenced_block(self):
        code, spec = extract_code_and_spec("no code fence here")
        self.assertIsNone(code)
        self.assertEqual(spec, "no code fence here")


if __name__ == "__main__":
    unittest.main()
