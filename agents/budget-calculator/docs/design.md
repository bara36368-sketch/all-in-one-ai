# LLM Budget Calculator - design notes

## Goal
Answer the question every Termux/Android LLM user asks before downloading a
model: "will it fit, how fast, and how long will my task take?" Pure
computation, offline, zero dependencies - because there is no existing tool
that does this for bandwidth-limited edge devices (idea pool #5).

## Architecture
```
estimate --params --bwt --prompt --out    one model/task
compare  --models "name:params;..."       table of several models
toplist  --max-ram                        best KB models that fit
```
All three commands are thin wrappers over pure functions; no state, no
files, no network.

## Design decisions
- **Model GB = params*bits/8/0.7.** The `0.7` is the quant packing factor
  the spec dictates (weights + dequant metadata), applied to the nominal
  `params*bits/8` byte count.
- **KV cache ≈ 3.6e-5 bytes per parameter per context token.** Derived from
  a GQA config (e.g. 3B model: 2 × layers × KV heads × head_dim × 2 bytes ≈
  a few hundred KB/token). One constant keeps the math honest without
  requiring layer/dim inputs; documented for auditability.
- **20% overhead** (`OVERHEAD = 0.20`) is added on top of weights + KV to
  cover activations, buffers, and the runtime.
- **Bandwidth is the binding constraint.** tokens/sec = `bw_gbps×1e9 /
  (params×1e9×bits/8)` - a 3B 4-bit model at 100 GB/s gives ~67 tok/s, in
  the ballpark of real edge runs. `--npu-tops` adds a compute-bound ceiling
  and `estimate` reports `min(bandwidth, npu)` so the user sees which limit
  bites.
- **Cost defaults to free.** On-device inference is $0; `--cloud-price`
  (USD per 1M tokens) is the only input that makes the number non-zero.
- **KB and `name:params` coexist** in `parse_models`: `;`-separated specs,
  each either a KB name or `label:params_billions`, so `compare` works with
  known models or hypotheticals. Unknown names raise `ValueError` (clean
  error + exit 1, no crash).
- **`toplist` quality heuristic is raw parameter count** - bigger = better
  for a fixed quant - sorted descending within the RAM budget. `--ctx` lets
  RAM include a realistic KV footprint.

## Failure modes
- Unknown model / malformed spec -> `ValueError`, printed, exit 1.
- `tps` of 0 -> latency is `inf` (guarded, no ZeroDivisionError).
- `toplist` with a tiny budget -> prints "no models fit", exit 0.

## Test coverage
- size formula + bit scaling; KV cache growth; peak-RAM overhead.
- tokens/sec from bandwidth, NPU ceiling, latency (+ zero-tps edge).
- local-free vs cloud cost math.
- KB resolution, custom specs, unknown-model error, `;` parsing, KB mix.
- compare rows math/ordering; toplist filter, order, empty result; KB names.
