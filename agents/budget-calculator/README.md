# LLM Budget Calculator

Estimates model size, RAM, throughput, latency, and cost for running LLMs on
Android/Termux hardware - pure math, no network, no dependencies.

## Quick start

```powershell
python budget.py estimate --params 3 --bwt 4 --prompt 512 --out 256 --mem-gb 4
python budget.py estimate --params 7 --mem-gb 4 --npu-tops 100
python budget.py compare --models "3b:0.4;7b:0.7;llama-3.2-3b"
python budget.py toplist --max-ram 4
python budget.py toplist --max-ram 8 --ctx 4096
```

## Built-in model KB

`name -> (params in billions, bits per weight)`: Qwen3 (0.6b/1.7b/4b),
Llama 3.2 (1b/3b), Gemma 3 (1b/4b), Phi-3 mini variants, Qwen2 1.5b. Use any
KB name in `--models`, or an arbitrary `name:params` spec.

## Formulas (documented in docs/design.md)

- on-disk model = `params * bits / 8 / 0.7`
- KV cache ≈ `3.6e-5 bytes/param × prompt tokens`
- peak RAM = (model + KV) × 1.2 (20% overhead)
- tokens/sec = `bandwidth (GB/s) / (params × bits / 8)`
- NPU ceiling = `TOPS × 1e12 / (2 × params)` (compute bound)
- cost = `$0` on-device, or `tokens × price-per-1M / 1e6` with `--cloud-price`

## Tests

```
python -m unittest discover -s tests
```
