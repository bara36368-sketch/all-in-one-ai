# AI Legacy Converter

Port legacy code (COBOL, PHP4, VB6, FORTRAN, Perl, classic ASP) to modern
languages with equivalent tests, via an LLM with a strict porting contract.

## Quick start

```
python legacy.py detect somefile.cob        # -> cobol
python legacy.py plan somefile.cbl          # migration plan (steps + risks)
python legacy.py convert invoice.cob        # -> invoice.py (+ invoice_test.py)
python legacy.py convert old.bas --out-lang typescript
python legacy.py convert *.frm --out-lang go --out-dir ./converted
python legacy.py batch ./legacy_src --out-lang python --out-dir ./out
```

## Legacy languages

| Lang | Extensions |
|---|---|
| COBOL | .cob .cbl .cobol .cpy |
| PHP4 | .php .php3 .php4 |
| VB6 | .bas .frm .cls .vbp .vb |
| FORTRAN | .f .f77 .for |
| Perl | .pl .pm |
| Classic ASP | .asp |

## Conversion contract

The LLM is told: preserve behavior exactly (edge cases, error handling),
write idiomatic target language (never a 1:1 transliteration), and include
equivalent tests. `convert` splits the output into the main module and a
`*_test` file.

## Model

Same routing as the other agents: cloud key in `.env` or local androidllm at
`127.0.0.1:8080`.

## Tests

```
python -m unittest discover -s tests -v
```
