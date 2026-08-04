"""LLM Budget Calculator - inference time/cost estimator for Android/Termux.

Pure math, no network. Estimates model size in GB, KV cache, peak RAM,
bandwidth-limited tokens/sec, latency, and cost for a given prompt/task.
A built-in KB maps known models to (params_billions, bits_per_weight).

Constants (documented in docs/design.md):
  - 4-bit weights stream as ~params*bits/8 bytes per token
  - KV cache ~= 3.6e-5 bytes per parameter per context token
  - ~20% runtime overhead on peak RAM
  - model on-disk size = params*bits/8/0.7 (quant packing factor)

Commands:
  budget estimate --params 3 --bwt 4 --prompt 512 --out 256
      [--tokens-persec X] [--mem-gb 4] [--npu-tops 100] [--bw-gbps 100]
      [--cloud-price 0.5]
  budget compare --models "3b:0.4;7b:0.7" [--bw-gbps 100] [--tokens 1000]
      [--ctx 2048]
  budget toplist [--max-ram 4] [--ctx 2048]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

OVERHEAD = 0.20
KV_BYTES_PER_PARAM = 3.6e-5

MODEL_KB = {
    "qwen3-0.6b": (0.6, 4),
    "qwen3-1.7b": (1.7, 4),
    "qwen3-4b": (4.0, 4),
    "llama-3.2-1b": (1.2, 4),
    "llama-3.2-3b": (3.2, 4),
    "gemma-3-1b": (1.0, 4),
    "gemma-3-4b": (4.0, 4),
    "phi-3-mini": (3.8, 4),
    "phi-3.5-mini": (3.8, 4),
    "qwen2-1.5b": (1.5, 4),
}


def model_gb(params_b, bwt):
    """On-disk model size: params * bits / 8 with a 0.7 quant packing factor."""
    return params_b * bwt / 8.0 / 0.7


def kv_cache_gb(params_b, prompt_tokens):
    """KV cache estimate for a prompt length."""
    return params_b * 1e9 * KV_BYTES_PER_PARAM * prompt_tokens / (1024 ** 3)


def peak_ram_gb(params_b, bwt, prompt_tokens):
    """Weights + KV cache plus the runtime overhead fraction."""
    return (model_gb(params_b, bwt) + kv_cache_gb(params_b, prompt_tokens)) * (1 + OVERHEAD)


def tokens_per_sec_bw(bw_gbps, params_b, bwt):
    """Memory-bandwidth-limited tokens/sec for weight stream loads."""
    bytes_per_token = params_b * 1e9 * bwt / 8.0
    if not bytes_per_token:
        return 0.0
    return bw_gbps * 1e9 / bytes_per_token


def npu_tokens_per_sec(tops, params_b):
    """NPU compute-bound ceiling: ~2 ops per param per token."""
    if not params_b:
        return 0.0
    return tops * 1e12 / (2.0 * params_b * 1e9)


def latency_sec(prompt, out, tps):
    """Time to process prompt + out tokens at a given tps."""
    if not tps:
        return float("inf")
    return (prompt + out) / tps


def cloud_cost(tokens_total, price_per_m):
    """USD cost at a $/1M-token price; None means on-device (free)."""
    if price_per_m is None:
        return 0.0
    return tokens_total * price_per_m / 1_000_000.0


def resolve_model_spec(spec):
    """Turn 'name:params' or a KB name into (label, params_b, bwt)."""
    if ":" in spec:
        label, params = spec.rsplit(":", 1)
        try:
            return label, float(params), 4
        except ValueError:
            raise ValueError(f"bad params in '{spec}' (expected name:params)")
    if spec in MODEL_KB:
        params, bwt = MODEL_KB[spec]
        return spec, params, bwt
    raise ValueError(f"unknown model '{spec}' (use name:params or a KB name)")


def parse_models(specs):
    """Parse ';'-separated model specs into a list of (label, params, bwt)."""
    out = []
    for part in [s.strip() for s in specs.split(";")]:
        if not part:
            continue
        out.append(resolve_model_spec(part))
    return out


def compare_rows(specs, bw_gbps, tokens, ctx=2048):
    """Table rows: size GB, RAM, bandwidth tokens/sec, task minutes."""
    rows = []
    for label, params_b, bwt in specs:
        gb = model_gb(params_b, bwt)
        ram = peak_ram_gb(params_b, bwt, ctx)
        tps = tokens_per_sec_bw(bw_gbps, params_b, bwt)
        minutes = (tokens / tps) / 60.0 if tps else float("inf")
        rows.append({"model": label, "params": params_b, "gb": gb, "ram": ram,
                     "tps": tps, "minutes": minutes})
    return rows


def toplist(max_ram, ctx=2048):
    """KB models that fit in max_ram, best quality (largest) first."""
    fits = []
    for name, (params_b, bwt) in MODEL_KB.items():
        ram = peak_ram_gb(params_b, bwt, ctx)
        if ram <= max_ram:
            fits.append((name, params_b, bwt, ram))
    fits.sort(key=lambda x: x[1], reverse=True)
    return fits


def cmd_estimate(args):
    params_b = args.params
    bwt = args.bwt
    prompt = args.prompt
    out = args.out
    bw_tps = tokens_per_sec_bw(args.bw_gbps, params_b, bwt)
    npu_tps = npu_tokens_per_sec(args.npu_tops, params_b) if args.npu_tops else float("inf")
    tps = args.tokens_persec if args.tokens_persec else min(bw_tps, npu_tps)
    gb = model_gb(params_b, bwt)
    kv = kv_cache_gb(params_b, prompt)
    ram = peak_ram_gb(params_b, bwt, prompt)
    lat = latency_sec(prompt, out, tps)
    cost = cloud_cost(prompt + out, args.cloud_price)
    print(f"params: {params_b}B @ {bwt}-bit")
    print(f"model:  {gb:.2f} GB")
    print(f"kv-cache (prompt={prompt}): {kv:.3f} GB")
    print(f"peak RAM: {ram:.2f} GB")
    print(f"tokens/sec: {tps:.1f} (bandwidth limit {bw_tps:.1f}"
          + (f", NPU ceiling {npu_tps:.1f}" if args.npu_tops else "") + ")")
    print(f"latency: {lat:.1f}s ({(prompt + out)} tokens)")
    if args.mem_gb and ram > args.mem_gb:
        print(f"warning: needs {ram:.2f} GB but only {args.mem_gb} GB available")
    elif args.mem_gb:
        print(f"fits in {args.mem_gb} GB RAM: yes")
    if args.cloud_price:
        print(f"cost: ${cost:.4f} (cloud @ ${args.cloud_price:.2f}/1M tokens)")
    else:
        print("cost: $0.00 (local / on-device)")
    return 0


def cmd_compare(args):
    try:
        specs = parse_models(args.models)
    except ValueError as e:
        print(e)
        return 1
    rows = compare_rows(specs, args.bw_gbps, args.tokens, ctx=args.ctx)
    print(f"{'model':16} {'params':7} {'GB':7} {'RAM GB':8} {'tok/s':8} {'minutes':8}")
    for r in rows:
        print(f"{r['model']:16} {r['params']:6.2f}B {r['gb']:6.2f} {r['ram']:7.2f} "
              f"{r['tps']:7.1f} {r['minutes']:7.2f}")
    return 0


def cmd_toplist(args):
    rows = toplist(args.max_ram, ctx=args.ctx)
    if not rows:
        print(f"no models fit in {args.max_ram} GB RAM")
        return 0
    print(f"models fitting in <= {args.max_ram} GB RAM (best quality first):")
    for name, params_b, bwt, ram in rows:
        print(f"  {name:16} {params_b:5.1f}B {bwt}-bit  RAM {ram:6.2f} GB")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="budget", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("estimate", help="estimate one model/task")
    p.add_argument("--params", type=float, required=True, help="params in billions")
    p.add_argument("--bwt", type=int, default=4, help="bits per weight")
    p.add_argument("--prompt", type=int, default=512, help="prompt tokens")
    p.add_argument("--out", type=int, default=256, help="output tokens")
    p.add_argument("--tokens-persec", type=float, help="override measured tps")
    p.add_argument("--mem-gb", type=float, help="device RAM to check fit against")
    p.add_argument("--npu-tops", type=float, help="NPU compute ceiling in TOPS")
    p.add_argument("--bw-gbps", type=float, default=100.0, help="memory bandwidth")
    p.add_argument("--cloud-price", type=float, help="USD per 1M tokens")

    p = sub.add_parser("compare", help="compare several models in a table")
    p.add_argument("--models", required=True, help="e.g. '3b:0.4;7b:0.7' or KB names")
    p.add_argument("--bw-gbps", type=float, default=100.0)
    p.add_argument("--tokens", type=int, default=1000, help="task size in tokens")
    p.add_argument("--ctx", type=int, default=2048, help="reference context for RAM")

    p = sub.add_parser("toplist", help="models fitting in a RAM budget")
    p.add_argument("--max-ram", type=float, default=4.0)
    p.add_argument("--ctx", type=int, default=2048)

    args = parser.parse_args(argv)

    if args.cmd == "estimate":
        return cmd_estimate(args)
    if args.cmd == "compare":
        return cmd_compare(args)
    if args.cmd == "toplist":
        return cmd_toplist(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
