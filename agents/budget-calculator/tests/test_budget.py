import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from budget import (
    MODEL_KB,
    cloud_cost,
    compare_rows,
    kv_cache_gb,
    latency_sec,
    model_gb,
    npu_tokens_per_sec,
    parse_models,
    peak_ram_gb,
    resolve_model_spec,
    tokens_per_sec_bw,
    toplist,
)


class TestModelSize(unittest.TestCase):
    def test_size_formula(self):
        self.assertAlmostEqual(model_gb(3, 4), 3 * 4 / 8 / 0.7)

    def test_size_scales_with_bits(self):
        self.assertGreater(model_gb(3, 8), model_gb(3, 4))

    def test_kv_cache_grows_with_prompt(self):
        self.assertGreater(kv_cache_gb(3, 4096), kv_cache_gb(3, 512))
        self.assertGreater(kv_cache_gb(3, 512), 0.0)

    def test_peak_ram_includes_overhead(self):
        bare = model_gb(3, 4) + kv_cache_gb(3, 512)
        self.assertGreater(peak_ram_gb(3, 4, 512), bare)


class TestThroughput(unittest.TestCase):
    def test_tokens_per_sec_from_bandwidth(self):
        tps = tokens_per_sec_bw(100, 3, 4)
        self.assertAlmostEqual(tps, 100e9 / (3e9 * 4 / 8))

    def test_tps_slower_for_bigger_model(self):
        self.assertGreater(tokens_per_sec_bw(100, 1, 4), tokens_per_sec_bw(100, 7, 4))

    def test_npu_ceiling(self):
        self.assertAlmostEqual(npu_tokens_per_sec(100, 3), 100e12 / (2 * 3e9))

    def test_latency(self):
        self.assertAlmostEqual(latency_sec(512, 256, 100), 768 / 100)

    def test_latency_zero_tps_inf(self):
        self.assertEqual(latency_sec(10, 10, 0), float("inf"))


class TestCost(unittest.TestCase):
    def test_local_free(self):
        self.assertEqual(cloud_cost(1000, None), 0.0)

    def test_cloud_price(self):
        self.assertAlmostEqual(cloud_cost(1000000, 0.5), 0.5)
        self.assertAlmostEqual(cloud_cost(500000, 2.0), 1.0)


class TestModels(unittest.TestCase):
    def test_kb_resolution(self):
        label, params, bwt = resolve_model_spec("llama-3.2-3b")
        self.assertEqual(label, "llama-3.2-3b")
        self.assertEqual(params, 3.2)
        self.assertEqual(bwt, 4)

    def test_custom_spec(self):
        label, params, bwt = resolve_model_spec("my-model:7.5")
        self.assertEqual(label, "my-model")
        self.assertEqual(params, 7.5)
        self.assertEqual(bwt, 4)

    def test_unknown_model_raises(self):
        with self.assertRaises(ValueError):
            resolve_model_spec("no-such-model")

    def test_parse_models_semicolons(self):
        specs = parse_models("3b:0.4;7b:0.7")
        self.assertEqual([s[0] for s in specs], ["3b", "7b"])
        self.assertEqual(specs[1][1], 0.7)

    def test_parse_models_kb_mix(self):
        specs = parse_models("llama-3.2-3b;7b:0.7")
        self.assertEqual(specs[0][0], "llama-3.2-3b")


class TestCompareToplist(unittest.TestCase):
    def test_compare_rows_math(self):
        rows = compare_rows([("m", 3, 4)], bw_gbps=100, tokens=1000, ctx=512)
        self.assertAlmostEqual(rows[0]["gb"], model_gb(3, 4))
        self.assertAlmostEqual(rows[0]["ram"], peak_ram_gb(3, 4, 512))
        self.assertAlmostEqual(rows[0]["minutes"], (1000 / tokens_per_sec_bw(100, 3, 4)) / 60)

    def test_compare_ordering(self):
        rows = compare_rows([("big", 7, 4), ("small", 1, 4)], bw_gbps=100, tokens=1000)
        by_name = {r["model"]: r for r in rows}
        self.assertGreater(by_name["big"]["gb"], by_name["small"]["gb"])
        self.assertGreater(by_name["small"]["tps"], by_name["big"]["tps"])

    def test_toplist_filters_by_ram(self):
        rows = toplist(max_ram=4, ctx=2048)
        for _, _params, _bwt, ram in rows:
            self.assertLessEqual(ram, 4)

    def test_toplist_order_best_first(self):
        rows = toplist(max_ram=8, ctx=2048)
        params = [p for _, p, _b, _r in rows]
        self.assertEqual(params, sorted(params, reverse=True))

    def test_toplist_empty_for_tiny_ram(self):
        self.assertEqual(toplist(max_ram=0.1, ctx=2048), [])

    def test_kb_has_expected_names(self):
        for name in ("qwen3-1.7b", "llama-3.2-3b", "gemma-3-1b", "phi-3-mini"):
            self.assertIn(name, MODEL_KB)


if __name__ == "__main__":
    unittest.main()
