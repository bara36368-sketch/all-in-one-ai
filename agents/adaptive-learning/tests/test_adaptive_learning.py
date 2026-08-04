import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from adaptive_learning import (
    DEFAULT_EASE, add_days, apply_sm2, import_csv, is_due, load_cards, main,
    new_card, quiz, review, save_cards, schedule, stats, today,
)


def _tmp_store():
    d = tempfile.mkdtemp()
    return os.path.join(d, "cards.json"), d


class TestSm2Math(unittest.TestCase):
    def test_score5_box_up_and_interval_doubles(self):
        card = new_card("q", "a")
        apply_sm2(card, 5)
        self.assertEqual(card["box"], 1)
        self.assertEqual(card["interval_days"], 6)
        self.assertGreater(card["due"], today())

    def test_score5_deep_box_grows_by_ease(self):
        card = {"id": "x", "question": "q", "answer": "a", "box": 4,
                "interval_days": 90, "due": today(), "ease": 2.5, "created": today()}
        apply_sm2(card, 5)
        self.assertEqual(card["box"], 5)
        self.assertGreater(card["interval_days"], 90)

    def test_score3_resets_to_box0_interval1(self):
        card = {"id": "x", "question": "q", "answer": "a", "box": 3,
                "interval_days": 45, "due": today(), "ease": 2.5, "created": today()}
        apply_sm2(card, 3)
        self.assertEqual(card["box"], 0)
        self.assertEqual(card["interval_days"], 1)
        self.assertEqual(card["due"], add_days(today(), 1))

    def test_score_above_max_still_passes(self):
        card = new_card("q", "a")
        apply_sm2(card, 5)
        self.assertEqual(card["box"], 1)


class TestDueLogic(unittest.TestCase):
    def test_new_card_box_zero_and_due_today(self):
        card = new_card("q", "a")
        self.assertEqual(card["box"], 0)
        self.assertEqual(card["interval_days"], 1)
        self.assertEqual(card["due"], today())
        self.assertEqual(card["ease"], DEFAULT_EASE)
        self.assertTrue(is_due(card))

    def test_due_past_listed(self):
        store, d = _tmp_store()
        try:
            card = new_card("q", "a", ref=add_days(today(), -2))
            save_cards(store, [card])
            due = review(store, score=4)
            self.assertEqual(len(due), 1)
            self.assertEqual(due[0]["id"], card["id"])
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_due_future_not_listed(self):
        store, d = _tmp_store()
        try:
            card = new_card("q", "a", ref=add_days(today(), 5))
            save_cards(store, [card])
            due = review(store, score=4)
            self.assertEqual(due, [])
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_is_due_with_ref(self):
        card = new_card("q", "a", ref="2026-01-01")
        self.assertFalse(is_due(card, ref="2025-12-31"))
        self.assertTrue(is_due(card, ref="2026-01-01"))
        self.assertTrue(is_due(card, ref="2026-01-02"))

    def test_review_persists_changes(self):
        store, d = _tmp_store()
        try:
            save_cards(store, [new_card("q", "a", ref=add_days(today(), -1))])
            review(store, score=5)
            cards = load_cards(store)
            self.assertEqual(len(cards), 1)
            self.assertEqual(cards[0]["box"], 1)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_review_limit(self):
        store, d = _tmp_store()
        try:
            save_cards(store, [new_card(f"q{i}", "a", ref=add_days(today(), -3))
                               for i in range(3)])
            due = review(store, limit=2, score=4)
            self.assertEqual(len(due), 2)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_review_cli_noninteractive(self):
        store, d = _tmp_store()
        try:
            out = io.StringIO()
            with unittest.mock.patch("sys.stdout", new_callable=lambda: out):
                rc = main(["review", "--score", "4", "--store", store])
            self.assertEqual(rc, 0)
            self.assertIn("0 card(s) reviewed", out.getvalue())
            main(["new", "--q", "what?", "--a", "42", "--store", store])
            with unittest.mock.patch("sys.stdout", new_callable=lambda: out):
                rc = main(["review", "--score", "5", "--store", store])
            self.assertEqual(rc, 0)
            cards = load_cards(store)
            self.assertEqual(cards[0]["box"], 1)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


class TestSchedule(unittest.TestCase):
    def test_schedule_counts(self):
        store, d = _tmp_store()
        try:
            cards = [
                new_card("a", "a", ref=add_days(today(), -1)),
                new_card("b", "b", ref=add_days(today(), -1)),
                new_card("c", "c", ref=add_days(today(), 3)),
                new_card("d", "d", ref=today()),
            ]
            cards[0]["box"] = 2
            cards[1]["box"] = 0
            save_cards(store, cards)
            s = schedule(store, ref=today(), days=7)
            self.assertEqual(s["total"], 4)
            self.assertEqual(s["due_today"], 3)
            self.assertEqual(s["boxes"][0], 3)
            self.assertEqual(s["boxes"][2], 1)
            by_date = {x["date"]: x["count"] for x in s["next_days"]}
            self.assertEqual(by_date[add_days(today(), 3)], 1)
            self.assertEqual(by_date[today()], 1)
            self.assertEqual(len(s["next_days"]), 7)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_schedule_cli_json(self):
        store, d = _tmp_store()
        try:
            main(["new", "--q", "q", "--a", "a", "--store", store])
            out = io.StringIO()
            with unittest.mock.patch("sys.stdout", new_callable=lambda: out):
                rc = main(["schedule", "--json", "--store", store])
            self.assertEqual(rc, 0)
            data = json.loads(out.getvalue())
            self.assertIn("due_today", data)
            self.assertIn("boxes", data)
            self.assertIn("next_days", data)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


class TestImport(unittest.TestCase):
    def test_import_csv_adds_cards(self):
        store, d = _tmp_store()
        try:
            csv_path = os.path.join(d, "cards.csv")
            with open(csv_path, "w", encoding="utf-8") as f:
                f.write("question,answer\n")
                f.write("What is 2+2?,4\n")
                f.write("What is rust?,a systems language\n")
                f.write(",\n")
                f.write("only question\n")
            added = import_csv(store, csv_path)
            self.assertEqual(added, 3)
            cards = load_cards(store)
            self.assertEqual(len(cards), 3)
            self.assertEqual(cards[0]["question"], "What is 2+2?")
            self.assertEqual(cards[0]["answer"], "4")
            self.assertTrue(all(c["box"] == 0 for c in cards))
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_import_cli(self):
        store, d = _tmp_store()
        try:
            csv_path = os.path.join(d, "c.csv")
            with open(csv_path, "w", encoding="utf-8") as f:
                f.write("a,1\nb,2\n")
            out = io.StringIO()
            with unittest.mock.patch("sys.stdout", new_callable=lambda: out):
                rc = main(["import", csv_path, "--store", store])
            self.assertEqual(rc, 0)
            self.assertIn("imported 2 card(s)", out.getvalue())
            self.assertEqual(len(load_cards(store)), 2)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


class TestQuiz(unittest.TestCase):
    def test_quiz_python_kb(self):
        qas = quiz("python", count=2, router=None)
        self.assertEqual(len(qas), 2)
        self.assertTrue(all(q and a for q, a in qas))

    def test_quiz_rust_sql_kb(self):
        self.assertTrue(quiz("rust", count=3, router=None))
        self.assertTrue(quiz("sql", count=3, router=None))

    def test_quiz_count_capped(self):
        qas = quiz("python", count=99, router=None)
        self.assertLessEqual(len(qas), 5)

    def test_quiz_unknown_subject_empty(self):
        self.assertEqual(quiz("quantum", router=None), [])

    def test_quiz_llm_failure_falls_back_to_kb(self):
        class BoomRouter:
            def route(self, messages, **kwargs):
                raise RuntimeError("llm down")

        qas = quiz("python", count=2, router=BoomRouter())
        self.assertEqual(len(qas), 2)

    def test_quiz_llm_success_path(self):
        class FakeRouter:
            def route(self, messages, **kwargs):
                content = json.dumps([{"q": "Q1", "a": "A1"}, {"q": "Q2", "a": "A2"}])
                return "fake", {"choices": [{"message": {"content": content}}]}

        qas = quiz("rust", count=2, router=FakeRouter())
        self.assertEqual(qas, [("Q1", "A1"), ("Q2", "A2")])

    def test_quiz_cli_kb_fallback(self):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", new_callable=lambda: out):
            rc = main(["quiz", "--subject", "python", "--count", "2"])
        self.assertEqual(rc, 0)
        self.assertIn("Q:", out.getvalue())


class TestStats(unittest.TestCase):
    def test_stats_empty(self):
        store, d = _tmp_store()
        try:
            s = stats(store)
            self.assertEqual(s["total"], 0)
            self.assertEqual(s["avg_ease"], 0.0)
            self.assertEqual(s["boxes"], {})
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_stats_distribution(self):
        store, d = _tmp_store()
        try:
            cards = [new_card("a", "a"), new_card("b", "b"), new_card("c", "c")]
            cards[0]["box"] = 0
            cards[1]["box"] = 1
            cards[2]["box"] = 1
            save_cards(store, cards)
            s = stats(store)
            self.assertEqual(s["total"], 3)
            self.assertAlmostEqual(s["avg_ease"], DEFAULT_EASE, places=3)
            self.assertEqual(s["boxes"], {0: 1, 1: 2})
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


class TestStore(unittest.TestCase):
    def test_corrupt_store_recovery(self):
        store, d = _tmp_store()
        try:
            with open(store, "w", encoding="utf-8") as f:
                f.write("this is not json {{{")
            err = io.StringIO()
            with unittest.mock.patch("sys.stderr", new_callable=lambda: err):
                cards = load_cards(store)
            self.assertEqual(cards, [])
            self.assertIn("warning", err.getvalue().lower())
            s = schedule(store)
            self.assertEqual(s["total"], 0)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_non_list_store_treated_empty(self):
        store, d = _tmp_store()
        try:
            with open(store, "w", encoding="utf-8") as f:
                f.write(json.dumps({"cards": []}))
            self.assertEqual(load_cards(store), [])
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_new_cmd_adds_card(self):
        store, d = _tmp_store()
        try:
            out = io.StringIO()
            with unittest.mock.patch("sys.stdout", new_callable=lambda: out):
                rc = main(["new", "--q", "hello", "--a", "world", "--store", store])
            self.assertEqual(rc, 0)
            cards = load_cards(store)
            self.assertEqual(len(cards), 1)
            self.assertEqual(cards[0]["question"], "hello")
            self.assertEqual(cards[0]["box"], 0)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
