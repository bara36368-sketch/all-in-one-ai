import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from borrow import KNOWLEDGE_BASE, kb_explain, extract_error_codes


class TestKb(unittest.TestCase):
    def test_known_codes_have_all_fields(self):
        for code, entry in KNOWLEDGE_BASE.items():
            self.assertIn("title", entry, code)
            self.assertIn("why", entry, code)
            self.assertIn("fixes", entry, code)
            self.assertGreaterEqual(len(entry["fixes"]), 2, code)

    def test_covers_core_errors(self):
        for code in ("E0382", "E0502", "E0499", "E0597", "E0596"):
            self.assertIn(code, KNOWLEDGE_BASE)

    def test_kb_explain_known(self):
        out = kb_explain("E0382")
        self.assertIn("use of moved value", out)
        self.assertIn("WHY", out)
        self.assertIn("FIXES", out)

    def test_kb_explain_unknown(self):
        self.assertIsNone(kb_explain("E9999"))


class TestErrorExtraction(unittest.TestCase):
    def test_extracts_codes(self):
        text = "error[E0382]: use of moved value\nerror[E0502]: cannot borrow"
        codes = extract_error_codes(text)
        self.assertIn("E0382", codes)
        self.assertIn("E0502", codes)

    def test_no_codes(self):
        self.assertEqual(extract_error_codes("all good"), [])

    def test_dedupes(self):
        text = "E0382\nE0382\nE0596"
        self.assertEqual(extract_error_codes(text), ["E0382", "E0596"])


if __name__ == "__main__":
    unittest.main()
