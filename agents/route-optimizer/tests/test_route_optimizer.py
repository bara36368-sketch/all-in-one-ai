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

from route_optimizer import (
    build_router, format_result, haversine_km, load_stops, main, parse_vroom,
    plan_to_stops, route_schedule, solve, solve_greedy, two_opt, vroom_payload,
    windows_respected,
)


def _tmp_store():
    d = tempfile.mkdtemp()
    return os.path.join(d, "stops.json"), d


class TestHaversine(unittest.TestCase):
    def test_zero_distance(self):
        self.assertEqual(haversine_km(0.0, 0.0, 0.0, 0.0), 0.0)

    def test_one_degree_lon_at_equator(self):
        km = haversine_km(0.0, 0.0, 0.0, 1.0)
        self.assertAlmostEqual(km, 111.195, delta=0.5)

    def test_symmetric(self):
        a = haversine_km(40.0, -74.0, 34.0, -118.0)
        b = haversine_km(34.0, -118.0, 40.0, -74.0)
        self.assertAlmostEqual(a, b, delta=1e-9)


class TestGreedy(unittest.TestCase):
    def _stops(self):
        return [
            {"name": "A", "lat": 0.0, "lng": 0.0, "duration_min": 5.0,
             "window_start": None, "window_end": None},
            {"name": "B", "lat": 0.0, "lng": 0.01, "duration_min": 5.0,
             "window_start": None, "window_end": None},
            {"name": "C", "lat": 1.0, "lng": 1.0, "duration_min": 5.0,
             "window_start": None, "window_end": None},
        ]

    def test_greedy_shorter_than_input_order(self):
        stops = self._stops()
        result = solve_greedy(stops)
        order = result["routes"][0]["stops"]
        route_distance = result["total_distance_km"]
        input_order = [2, 0, 1]
        input_distance = route_schedule(input_order, stops)
        input_km = 0.0
        coords = [(s["lat"], s["lng"]) for s in stops]
        for i in range(len(input_order) - 1):
            a = coords[input_order[i]]
            b = coords[input_order[i + 1]]
            input_km += haversine_km(a[0], a[1], b[0], b[1])
        self.assertLess(route_distance, input_km)
        self.assertEqual(sorted(order), ["A", "B", "C"])

    def test_two_opt_improves_crossing_route(self):
        stops = [
            {"name": "A", "lat": 0.0, "lng": 0.0, "duration_min": 0.0},
            {"name": "B", "lat": 1.0, "lng": 1.0, "duration_min": 0.0},
            {"name": "C", "lat": 2.0, "lng": 0.0, "duration_min": 0.0},
            {"name": "D", "lat": 3.0, "lng": 3.0, "duration_min": 0.0},
        ]
        coords = [(s["lat"], s["lng"]) for s in stops]
        crossing = [0, 2, 1, 3]
        best = two_opt(crossing, coords, None, max_iters=50)
        self.assertNotEqual(best, crossing)
        self.assertEqual(sorted(best), [0, 1, 2, 3])

    def test_two_opt_shorter_distance(self):
        stops = [
            {"name": "A", "lat": 0.0, "lng": 0.0, "duration_min": 0.0},
            {"name": "B", "lat": 1.0, "lng": 1.0, "duration_min": 0.0},
            {"name": "C", "lat": 2.0, "lng": 0.0, "duration_min": 0.0},
            {"name": "D", "lat": 3.0, "lng": 3.0, "duration_min": 0.0},
        ]
        coords = [(s["lat"], s["lng"]) for s in stops]
        crossing = [0, 2, 1, 3]
        improved = two_opt(crossing, coords, None)

        def dist(route):
            total = 0.0
            for i in range(len(route) - 1):
                a = coords[route[i]]
                b = coords[route[i + 1]]
                total += haversine_km(a[0], a[1], b[0], b[1])
            return total

        self.assertLess(dist(improved), dist(crossing))

    def test_time_windows_respected(self):
        stops = [
            {"name": "early", "lat": 0.0, "lng": 0.0, "duration_min": 5.0,
             "window_start": 0.0, "window_end": 10.0},
            {"name": "late", "lat": 0.02, "lng": 0.02, "duration_min": 5.0,
             "window_start": None, "window_end": None},
        ]
        result = solve_greedy(stops)
        route = result["routes"][0]["stops"]
        order = [0 if s == "early" else 1 for s in route]
        self.assertTrue(windows_respected(order, stops))
        sch = route_schedule(order, stops)
        self.assertLessEqual(sch[0]["arrival_min"], 10.0)

    def test_vehicle_splitting(self):
        stops = [
            {"name": f"s{i}", "lat": 0.0 + i * 0.01, "lng": 0.0 + i * 0.02,
             "duration_min": 3.0} for i in range(6)
        ]
        result = solve_greedy(stops, start={"name": "depot", "lat": 0.0, "lng": 0.0},
                              vehicle_count=2)
        self.assertEqual(len(result["routes"]), 2)
        names = [name for r in result["routes"] for name in r["stops"]]
        self.assertEqual(sorted(names), sorted(s["name"] for s in stops))
        self.assertEqual(len(set(names)), len(names))
        self.assertGreaterEqual(result["total_distance_km"], 0.0)

    def test_empty_stops(self):
        result = solve_greedy([])
        self.assertEqual(result["routes"], [])
        self.assertEqual(result["total_distance_km"], 0.0)


class TestVroom(unittest.TestCase):
    def test_payload_shape(self):
        stops = [{"name": "A", "lat": 1.0, "lng": 2.0, "duration_min": 4.0,
                  "window_start": 0.0, "window_end": 60.0}]
        payload = vroom_payload(stops, start={"name": "d", "lat": 0.0, "lng": 0.0},
                                vehicle_count=2)
        self.assertEqual(len(payload["vehicles"]), 2)
        self.assertEqual(payload["vehicles"][0]["start"], [0.0, 0.0])
        self.assertEqual(payload["jobs"][0]["location"], [2.0, 1.0])
        self.assertEqual(payload["jobs"][0]["service"], 4.0)
        self.assertEqual(payload["jobs"][0]["time_windows"], [[0.0, 60.0]])

    def test_parse_vroom(self):
        resp = {"routes": [
            {"vehicle": 0, "steps": [
                {"type": "start", "id": -1},
                {"type": "job", "id": 3},
                {"type": "job", "id": 0},
            ]},
        ]}
        self.assertEqual(parse_vroom(resp), [[3, 0]])

    def test_falls_back_to_greedy_when_post_raises(self):
        stops = [{"name": "A", "lat": 0.0, "lng": 0.0, "duration_min": 1.0},
                 {"name": "B", "lat": 0.01, "lng": 0.01, "duration_min": 1.0}]

        def boom(url, payload):
            raise ConnectionError("server down")

        result = solve(stops, method="vroom", post_fn=boom, vroom_url="http://x:3000")
        self.assertEqual(result["method"], "greedy")
        self.assertIn("fell back to greedy", result["note"])
        self.assertEqual(len(result["routes"][0]["stops"]), 2)

    def test_solve_vroom_success(self):
        stops = [{"name": "A", "lat": 0.0, "lng": 0.0, "duration_min": 1.0},
                 {"name": "B", "lat": 0.01, "lng": 0.01, "duration_min": 1.0}]

        def fake_post(url, payload):
            return {"routes": [{"steps": [
                {"type": "start"},
                {"type": "job", "id": 1},
                {"type": "job", "id": 0},
            ]}]}

        result = solve(stops, method="vroom", post_fn=fake_post, vroom_url="http://x:3000")
        self.assertEqual(result["method"], "vroom")
        self.assertEqual(result["routes"][0]["stops"], ["B", "A"])


class TestStopsCommand(unittest.TestCase):
    def test_add_list_remove_roundtrip(self):
        store, d = _tmp_store()
        try:
            rc = main(["stops", "--add", "A,0,0,5", "--add", "B,1,1,10",
                       "--store", store])
            self.assertEqual(rc, 0)
            stops = load_stops(store)
            self.assertEqual(len(stops), 2)
            self.assertEqual({s["name"] for s in stops}, {"A", "B"})
            self.assertEqual(stops[0]["duration_min"], 5.0)
            rc = main(["stops", "--remove", "A", "--store", store])
            self.assertEqual(rc, 0)
            stops = load_stops(store)
            self.assertEqual([s["name"] for s in stops], ["B"])
            rc = main(["stops", "--store", store])
            self.assertEqual(rc, 0)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_stops_from_file_replaces(self):
        store, d = _tmp_store()
        try:
            incoming = os.path.join(d, "incoming.json")
            with open(incoming, "w", encoding="utf-8") as f:
                json.dump({"stops": [
                    {"name": "X", "lat": 5.0, "lng": 5.0, "duration_min": 2.0,
                     "window_start": None, "window_end": None},
                    {"name": "Y", "lat": 6.0, "lng": 6.0, "duration_min": 3.0,
                     "window_start": None, "window_end": None},
                ]}, f)
            main(["stops", "--add", "A,0,0,5", "--store", store])
            rc = main(["stops", incoming, "--store", store])
            self.assertEqual(rc, 0)
            stops = load_stops(store)
            self.assertEqual([s["name"] for s in stops], ["X", "Y"])
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_stop_spec_with_commas_in_name(self):
        store, d = _tmp_store()
        try:
            main(["stops", "--add", "Joe's Cafe, Main St,0,0,15", "--store", store])
            stops = load_stops(store)
            self.assertEqual(stops[0]["name"], "Joe's Cafe, Main St")
            self.assertEqual(stops[0]["duration_min"], 15.0)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


class TestSolveReportCommands(unittest.TestCase):
    def test_solve_no_stops_returns_1(self):
        store, d = _tmp_store()
        try:
            with unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
                rc = main(["solve", "--store", store])
            self.assertEqual(rc, 1)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_json_report_shape(self):
        store, d = _tmp_store()
        try:
            main(["stops", "--add", "A,0,0,5", "--add", "B,0.01,0.01,5",
                  "--store", store])
            rc = main(["solve", "--store", store, "--start", "depot,0,0"])
            self.assertEqual(rc, 0)
            out = io.StringIO()
            with unittest.mock.patch("sys.stdout", new_callable=lambda: out):
                rc = main(["report", "--json", "--store", store])
            self.assertEqual(rc, 0)
            data = json.loads(out.getvalue())
            self.assertIn("total_distance_km", data)
            self.assertIn("total_time_min", data)
            self.assertIn("method", data)
            self.assertIn("routes", data)
            self.assertEqual(data["method"], "greedy")
            self.assertGreaterEqual(len(data["routes"][0]["stops"]), 2)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_report_before_solve_returns_1(self):
        store, d = _tmp_store()
        try:
            out = io.StringIO()
            with unittest.mock.patch("sys.stdout", new_callable=lambda: out):
                rc = main(["report", "--store", store])
            self.assertEqual(rc, 1)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


class TestPlan(unittest.TestCase):
    def test_plan_llm_failure_returns_1(self):
        store, d = _tmp_store()
        try:
            def boom():
                raise RuntimeError("no llm available")

            original = build_router
            import route_optimizer
            route_optimizer.build_router = boom
            err = io.StringIO()
            try:
                with unittest.mock.patch("sys.stderr", new_callable=lambda: err):
                    rc = main(["plan", "deliver to five places", "--store", store])
            finally:
                route_optimizer.build_router = original
            self.assertEqual(rc, 1)
            self.assertIn("manually", err.getvalue().lower())
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_plan_to_stops_parses_llm_json(self):
        class FakeRouter:
            def route(self, messages, **kwargs):
                content = json.dumps([
                    {"name": "Alpha", "lat": 1.0, "lng": 2.0, "duration_min": 5.0,
                     "window_start": None, "window_end": None},
                    {"name": "Beta", "lat": 3.0, "lng": 4.0, "duration_min": 6.0,
                     "window_start": 480.0, "window_end": 600.0},
                ])
                return "fake", {"choices": [{"message": {"content": content}}]}

        stops = plan_to_stops(FakeRouter(), "pick up A then B")
        self.assertEqual(len(stops), 2)
        self.assertEqual(stops[0]["name"], "Alpha")
        self.assertEqual(stops[1]["window_start"], 480.0)
        self.assertEqual(stops[1]["window_end"], 600.0)

    def test_plan_success_adds_stops(self):
        store, d = _tmp_store()
        try:
            class FakeRouter:
                def route(self, messages, **kwargs):
                    content = json.dumps([
                        {"name": "Gamma", "lat": 1.0, "lng": 1.0, "duration_min": 5.0,
                         "window_start": None, "window_end": None},
                    ])
                    return "fake", {"choices": [{"message": {"content": content}}]}

            original = build_router
            import route_optimizer
            route_optimizer.build_router = lambda: FakeRouter()
            try:
                out = io.StringIO()
                with unittest.mock.patch("sys.stdout", new_callable=lambda: out):
                    rc = main(["plan", "visit gamma", "--store", store])
            finally:
                route_optimizer.build_router = original
            self.assertEqual(rc, 0)
            self.assertIn("Gamma", out.getvalue())
            stops = load_stops(store)
            self.assertEqual([s["name"] for s in stops], ["Gamma"])
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_format_result(self):
        result = solve_greedy([{"name": "A", "lat": 0.0, "lng": 0.0, "duration_min": 1.0}],
                              start={"name": "depot", "lat": 0.0, "lng": 0.0})
        out = format_result(result, start={"name": "depot", "lat": 0.0, "lng": 0.0})
        self.assertIn("method: greedy", out)
        self.assertIn("depot -> A", out)


if __name__ == "__main__":
    unittest.main()
