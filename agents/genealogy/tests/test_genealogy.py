import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from genealogy import (
    FamilyStore, add_member, ancestors, build_restore_chain, empty_member,
    gedcom, link, parse_facts, render_ascii, render_json, roots, split_name,
)


def make_store(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    return FamilyStore(tmp.name), Path(tmp.name)


class TestStore(unittest.TestCase):
    def test_store_layout(self):
        store, root = make_store(self)
        self.assertTrue(store.assets.is_dir())
        self.assertFalse(store.members_path.exists())

    def test_members_roundtrip(self):
        store, root = make_store(self)
        members = {"A": empty_member("A")}
        store.save_members(members)
        self.assertEqual(store.load_members(), members)

    def test_corrupt_members_file(self):
        store, root = make_store(self)
        store.members_path.write_text("not json{{", encoding="utf-8")
        self.assertEqual(store.load_members(), {})

    def test_pending_roundtrip(self):
        store, root = make_store(self)
        store.save_pending([{"kind": "member", "name": "A"}])
        self.assertEqual(store.load_pending(), [{"kind": "member", "name": "A"}])


class TestMembers(unittest.TestCase):
    def test_add_member(self):
        members = {}
        add_member(members, "Ada Lovelace", born="1815", place="London")
        self.assertIn("Ada Lovelace", members)
        self.assertEqual(members["Ada Lovelace"]["born"], "1815")

    def test_parent_link_creates_edge(self):
        members = {}
        add_member(members, "A", parents=["P"])
        self.assertIn("P", members["A"]["parents"])
        self.assertIn("A", members["P"]["children"])

    def test_parent_link_after_the_fact(self):
        members = {}
        add_member(members, "P")
        add_member(members, "C")
        link(members, "P", "C")
        self.assertEqual(members["C"]["parents"], ["P"])

    def test_self_parent_rejected(self):
        members = {}
        add_member(members, "A")
        with self.assertRaises(ValueError):
            link(members, "A", "A")

    def test_cycle_rejected(self):
        members = {}
        add_member(members, "A")
        add_member(members, "B")
        link(members, "A", "B")
        with self.assertRaises(ValueError):
            link(members, "B", "A")

    def test_grandparent_cycle_rejected(self):
        members = {}
        add_member(members, "G")
        add_member(members, "P")
        add_member(members, "C")
        link(members, "G", "P")
        link(members, "P", "C")
        with self.assertRaises(ValueError):
            link(members, "C", "G")

    def test_ancestors(self):
        members = {}
        add_member(members, "G")
        add_member(members, "P", parents=["G"])
        add_member(members, "C", parents=["P"])
        self.assertEqual(ancestors(members, "C"), {"P", "G"})


class TestTree(unittest.TestCase):
    def test_roots(self):
        members = {}
        add_member(members, "G")
        add_member(members, "P", parents=["G"])
        self.assertEqual(sorted(roots(members)), ["G"])

    def test_ascii_contains_names(self):
        members = {}
        add_member(members, "Grandpa")
        add_member(members, "Mom", parents=["Grandpa"])
        add_member(members, "Kid", parents=["Mom"])
        out = render_ascii(members)
        for name in ("Grandpa", "Mom", "Kid"):
            self.assertIn(name, out)

    def test_json_tree(self):
        members = {}
        add_member(members, "G")
        add_member(members, "C", parents=["G"])
        tree = render_json(members)
        self.assertEqual(tree[0]["name"], "G")
        self.assertEqual(tree[0]["children"][0]["name"], "C")


class TestGedcom(unittest.TestCase):
    def test_indi_records(self):
        members = {}
        add_member(members, "Jane Doe", born="1950")
        add_member(members, "John Smith", born="1948")
        g = gedcom(members)
        self.assertIn("0 @I1@ INDI", g)
        self.assertIn("1 NAME Jane /Doe/", g)
        self.assertIn("2 GIVN Jane", g)
        self.assertIn("2 SURN Doe", g)
        self.assertIn("1 BIRT", g)
        self.assertIn("2 DATE 1950", g)

    def test_fam_records(self):
        members = {}
        add_member(members, "Father")
        add_member(members, "Mother")
        add_member(members, "Child", parents=["Father", "Mother"])
        g = gedcom(members)
        self.assertIn("0 @F1@ FAM", g)
        self.assertIn("1 HUSB @I1@", g)
        self.assertIn("1 WIFE @I2@", g)
        self.assertIn("1 CHIL @I3@", g)

    def test_head_and_trlr(self):
        members = {}
        add_member(members, "Solo")
        g = gedcom(members)
        self.assertTrue(g.startswith("0 HEAD"))
        self.assertTrue(g.rstrip().endswith("0 TRLR"))

    def test_export_writes_file(self):
        store, root = make_store(self)
        members = {"Ada": empty_member("Ada")}
        store.save_members(members)
        out = root / "tree.ged"
        out.write_text(gedcom(members), encoding="utf-8")
        content = out.read_text(encoding="utf-8")
        self.assertIn("1 NAME Ada /?/", content)


class TestSplitName(unittest.TestCase):
    def test_two_parts(self):
        self.assertEqual(split_name("Jane Doe"), ("Jane", "Doe"))

    def test_single_part(self):
        self.assertEqual(split_name("Cher"), ("Cher", "?"))


class TestRestore(unittest.TestCase):
    def test_no_tools(self):
        chain = build_restore_chain("p.jpg", "out", which_fn=lambda _: None)
        self.assertEqual(chain["steps"], [])
        self.assertEqual(len(chain["missing"]), 3)

    def test_all_tools(self):
        chain = build_restore_chain("p.jpg", "out",
                                    which_fn=lambda t: t in ("gfpgan", "realesrgan-ncnn-vulkan", "magick"))
        self.assertEqual(len(chain["steps"]), 3)
        self.assertIn("gfpgan", chain["command"])
        self.assertIn("realesrgan-ncnn-vulkan", chain["command"])
        self.assertIn("magick", chain["command"])

    def test_only_magick(self):
        chain = build_restore_chain("p.jpg", "out", which_fn=lambda t: t == "magick")
        self.assertEqual(len(chain["steps"]), 1)
        self.assertIn("magick", chain["steps"][0])


class TestFacts(unittest.TestCase):
    def test_parse_member(self):
        facts = parse_facts("member|Ada|1815|London")
        self.assertEqual(facts, [{"kind": "member", "name": "Ada", "born": "1815", "place": "London"}])

    def test_parse_edge(self):
        facts = parse_facts("edge|Mom|Kid")
        self.assertEqual(facts, [{"kind": "edge", "parent": "Mom", "child": "Kid"}])

    def test_parse_ignores_garbage(self):
        facts = parse_facts("hello\nmember|\n\nedge|only_parent\n")
        self.assertEqual(facts, [])


class TestCli(unittest.TestCase):
    def test_import_pending(self):
        store, root = make_store(self)
        store.save_pending([
            {"kind": "member", "name": "Ada", "born": "1815", "place": None},
            {"kind": "member", "name": "Byron"},
            {"kind": "edge", "parent": "Byron", "child": "Ada"},
        ])
        from genealogy import cmd_import_pending

        class A:
            pass
        args = A()
        rc = cmd_import_pending(args, store=store)
        self.assertEqual(rc, 0)
        members = store.load_members()
        self.assertIn("Ada", members)
        self.assertIn("Byron", members)
        self.assertEqual(members["Ada"]["parents"], ["Byron"])
        self.assertEqual(store.load_pending(), [])

    def test_import_pending_skips_invalid(self):
        store, root = make_store(self)
        store.save_pending([{"kind": "bogus", "name": "X"}])
        from genealogy import cmd_import_pending

        class A:
            pass
        rc = cmd_import_pending(A(), store=store)
        self.assertEqual(rc, 0)
        self.assertEqual(len(store.load_pending()), 1)


if __name__ == "__main__":
    unittest.main()

