# AI-Code Scanner

Offline security scanner for source code (py, js, ts, go, rs, java, php, rb)
that reports findings in human language with a fix suggestion for each.
Runs entirely on a curated regex pattern database - no model call needed.
An optional LLM deep-dive (`report --llm`) adds a prioritized model read of
the findings.

## Quick start

```
python scanner.py check app.py                    # single file
python scanner.py scan .                          # recursive scan
python scanner.py scan src --min-severity high    # only critical/high
python scanner.py report .                        # grouped text report
python scanner.py report . --format json          # machine-readable
python scanner.py report . --llm                  # + LLM deep-dive
```

## Pattern database

Each pattern has a severity (`critical`/`high`/`medium`/`low`), a plain
message, a concrete fix, and optional `langs` so language-specific rules
only fire on the right files.

| Pattern | Severity |
|---|---|
| SQL string concatenation | critical |
| `pickle.loads`, private keys in source | critical |
| `os.system`, `shell=True`, `eval`/`exec`/`compile` | high |
| command concatenation, hardcoded secrets, AWS keys | high |
| DES/3DES, `yaml.load`, XSS sinks, `unserialize` | high |
| subprocess spawns, md5/sha1, `random.Random`, path traversal, SSRF, weak password hashing | medium |

`--min-severity high` keeps `critical` and `high`; `medium` adds `medium`,
etc. Scanning skips `.git`, `node_modules`, `__pycache__`, `.venv`, `vendor`,
`target`, `dist`, `build`.

## LLM mode

`report --llm` builds a summary of the first 40 findings and asks the same
router as the other agents (cloud key in `.env` or local androidllm at
`127.0.0.1:8080`). If no provider is reachable the offline report still
prints and the deep-dive is skipped with a clear message.

## Tests

```
python -m unittest discover -s tests -v
```
