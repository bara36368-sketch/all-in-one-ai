import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from legacy import detect_legacy, extract_code, LEGACY


class TestDetect(unittest.TestCase):
    def test_cobol(self):
        for ext in (".cob", ".cbl", ".cobol", ".cpy"):
            self.assertEqual(detect_legacy(f"x{ext}"), "cobol", ext)

    def test_php(self):
        self.assertEqual(detect_legacy("index.php"), "php4")
        self.assertEqual(detect_legacy("old.php4"), "php4")

    def test_vb6(self):
        for ext in (".bas", ".frm", ".cls", ".vbp", ".vb"):
            self.assertEqual(detect_legacy(f"x{ext}"), "vb6", ext)

    def test_modern_not_legacy(self):
        self.assertIsNone(detect_legacy("main.py"))
        self.assertIsNone(detect_legacy("main.go"))
        self.assertIsNone(detect_legacy("main.ts"))

    def test_all_legacy_covered(self):
        self.assertIn("cobol", LEGACY)
        self.assertIn("php4", LEGACY)
        self.assertIn("vb6", LEGACY)
        for lang, prof in LEGACY.items():
            self.assertTrue(prof["extensions"], lang)
            self.assertTrue(prof["modern"], lang)


class TestExtractCode(unittest.TestCase):
    def test_fenced_blocks(self):
        text = '```python\nprint("hi")\n```\n```python\ndef test():\n    pass\n```'
        main, extras = extract_code(text)
        self.assertIn('print("hi")', main)
        self.assertEqual(len(extras), 1)
        self.assertIn("def test", extras[0])

    def test_no_blocks_fallback(self):
        main, extras = extract_code("plain code")
        self.assertEqual(main, "plain code")
        self.assertEqual(extras, [])


if __name__ == "__main__":
    unittest.main()
