import argparse
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from rag import (
    CHUNK_WORDS,
    K1,
    bm25_score,
    chunk_text,
    cmd_add,
    cmd_index,
    cmd_remove,
    cmd_stats,
    index_file,
    load_index,
    retrieve,
    tokenize,
)


def _write(root, name, text):
    p = Path(root) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class TestTokenizer(unittest.TestCase):
    def test_lowercase(self):
        self.assertEqual(tokenize("Hello WORLD"), ["hello", "world"])

    def test_punctuation_stripped(self):
        self.assertEqual(tokenize("foo, bar! baz's 123"), ["foo", "bar", "baz", "s", "123"])

    def test_empty(self):
        self.assertEqual(tokenize("   !!!  "), [])


class TestChunking(unittest.TestCase):
    def test_short_text_single_chunk(self):
        text = " ".join(["word"] * 100)
        self.assertEqual(len(chunk_text(text)), 1)

    def test_long_text_multiple_chunks(self):
        text = " ".join(["word"] * 1100)
        chunks = chunk_text(text)
        self.assertEqual(len(chunks), 3)
        for c in chunks:
            self.assertLessEqual(len(c.split()), CHUNK_WORDS)

    def test_exact_boundary(self):
        text = " ".join(["word"] * 512)
        self.assertEqual(len(chunk_text(text)), 1)


class TestIndexing(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name) / "store"
        self.args = argparse.Namespace(store=str(self.store))

    def tearDown(self):
        self.tmp.cleanup()

    def test_index_creates_store(self):
        src = Path(self.tmp.name) / "src"
        _write(src, "a.md", "alpha beta gamma\n" * 200)
        _write(src, "b.txt", "delta epsilon\n")
        self.assertEqual(cmd_index(argparse.Namespace(store=str(self.store), dir=str(src))), 0)
        index = load_index(self.store)
        self.assertIn("a.md", str(list(index["files"].keys())[0]))
        self.assertEqual(len(index["files"]), 2)

    def test_empty_dir_creates_empty_store(self):
        src = Path(self.tmp.name) / "empty"
        src.mkdir()
        self.assertEqual(cmd_index(argparse.Namespace(store=str(self.store), dir=str(src))), 0)
        index = load_index(self.store)
        self.assertEqual(index["files"], {})

    def test_skips_hidden_and_cache(self):
        src = Path(self.tmp.name) / "src"
        _write(src, "keep.md", "visible content")
        _write(src, ".hidden.md", "secret")
        _write(src, "__pycache__/junk.md", "cache")
        _write(src, ".git/config.md", "git")
        self.assertEqual(cmd_index(argparse.Namespace(store=str(self.store), dir=str(src))), 0)
        index = load_index(self.store)
        keys = list(index["files"].keys())
        self.assertEqual(len(keys), 1)
        self.assertIn("keep.md", keys[0])

    def test_index_non_dir(self):
        self.assertNotEqual(cmd_index(argparse.Namespace(store=str(self.store), dir="nope")), 0)

    def test_add_single_file(self):
        p = _write(self.tmp.name, "note.md", "hello world " * 100)
        self.assertEqual(cmd_add(argparse.Namespace(store=str(self.store), file=str(p))), 0)
        index = load_index(self.store)
        self.assertEqual(len(index["files"]), 1)

    def test_add_bad_extension(self):
        p = _write(self.tmp.name, "note.bin", "hello")
        self.assertNotEqual(cmd_add(argparse.Namespace(store=str(self.store), file=str(p))), 0)

    def test_add_missing_file(self):
        self.assertNotEqual(cmd_add(argparse.Namespace(
            store=str(self.store), file=str(Path(self.tmp.name) / "missing.md"))), 0)

    def test_remove(self):
        p = _write(self.tmp.name, "note.md", "hello world " * 100)
        cmd_add(argparse.Namespace(store=str(self.store), file=str(p)))
        self.assertEqual(cmd_remove(argparse.Namespace(store=str(self.store), file=str(p))), 0)
        index = load_index(self.store)
        self.assertEqual(index["files"], {})

    def test_remove_not_indexed(self):
        self.assertNotEqual(cmd_remove(argparse.Namespace(
            store=str(self.store), file=str(Path(self.tmp.name) / "nope.md"))), 0)

    def test_stats(self):
        src = Path(self.tmp.name) / "src"
        _write(src, "a.md", "alpha beta gamma\n" * 300)
        cmd_index(argparse.Namespace(store=str(self.store), dir=str(src)))
        self.assertEqual(cmd_stats(self.args), 0)


class TestRetrieval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name) / "store"
        src = Path(self.tmp.name) / "src"
        _write(src, "quantum.md", "quantum computing uses qubits and quantum "
                                   "superposition. " * 60)
        _write(src, "gardening.md", "gardening needs water, soil, and sunlight. " * 60)
        cmd_index(argparse.Namespace(store=str(self.store), dir=str(src)))
        self.index = load_index(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def test_search_ranks_matching_doc_first(self):
        results = retrieve(self.index, "quantum qubits", k=5)
        self.assertIn("quantum.md", Path(results[0][0]).name)
        self.assertGreater(results[0][1], 0.0)

    def test_search_k_limits(self):
        results = retrieve(self.index, "quantum", k=1)
        self.assertEqual(len(results), 1)

    def test_search_no_match_empty(self):
        self.assertEqual(retrieve(self.index, "zzzzzz"), [])

    def test_search_empty_query(self):
        self.assertEqual(retrieve(self.index, "  "), [])
        self.assertEqual(retrieve(self.index, ""), [])

    def test_empty_index_returns_empty(self):
        self.assertEqual(retrieve({"version": 1, "files": {}}, "anything"), [])

    def test_tfidf_algorithm_works(self):
        results = retrieve(self.index, "quantum qubits", k=5, algo="tfidf")
        self.assertEqual(len(results), 1)
        self.assertIn("quantum.md", Path(results[0][0]).name)

    def test_bm25_favors_high_term_frequency(self):
        chunks_a = {"1": {"chunks": [{"text": "alpha beta " * 50,
                                      "tokens": tokenize("alpha beta " * 50)}]}}
        chunks_b = {"2": {"chunks": [{"text": "alpha gamma",
                                      "tokens": tokenize("alpha " * 5 + " gamma")}]}}
        index = {"version": 1, "files": dict(chunks_a, **chunks_b)}
        flat_a = [(k, i, c["tokens"], c["text"])
                  for k, r in index["files"].items()
                  for i, c in enumerate(r["chunks"])]
        n = len(flat_a)
        avgdl = sum(len(t) for _, _, t, _ in flat_a) / n
        idf = {"alpha": 1.0, "beta": 1.0}
        sa = bm25_score(["alpha", "beta"], chunks_a["1"]["chunks"][0]["tokens"], n, avgdl, idf)
        sb = bm25_score(["alpha", "beta"], chunks_b["2"]["chunks"][0]["tokens"], n, avgdl, idf)
        self.assertGreater(sa, sb)
        self.assertEqual(K1, 1.5)


if __name__ == "__main__":
    unittest.main()
