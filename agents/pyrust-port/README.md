# Py -> Rust Port

Finds hot paths in a Python module and ports them to Rust with a PyO3
wrapper, so the slow Python stays the API and the hot loops get native
speed. Static scan is instant and offline; the LLM picks what to port and
writes the Rust.

Pipeline: **analyze -> plan -> port -> bench**

## Quick start

```
python pyrust.py analyze hotmath.py          # static hotspot scan (offline)
python pyrust.py plan hotmath.py             # LLM picks functions + strategy
python pyrust.py port hotmath.py --out-dir ./out   # Rust + PyO3 + glue.py
python pyrust.py bench --setup "import hotmath" --expr "hotmath.sum_squares(range(1000))"
```

`port` writes a `Cargo.toml`, `src/lib.rs` and `glue.py` you can build with
`maturin develop` (Rust toolchain needed only at build time).

## Hotspot scoring

Static scan scores each function:

- `for` / `while` loops: +3
- recursion, `sum/max/min/sort/filter`, `np.dot`/`matmul`, `range` loops: +2
- `else` on a function: +1
- Top-N (default 6) shown with matched patterns.

The LLM then decides which of those are worth porting (real compute vs I/O
waiting) and the PyO3 ownership strategy.

## Model

Cloud key in `.env` or local androidllm at `127.0.0.1:8080` - same router
as the other agents (`shared/`).

## Tests

```
python -m unittest discover -s tests -v
```
