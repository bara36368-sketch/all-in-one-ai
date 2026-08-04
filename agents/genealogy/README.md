# AI Genealogy

Restore old photos, OCR old documents, and build a family tree from
conversations. Offline-first: the people store, tree rendering and GEDCOM
export need no model at all; the LLM only helps with guided interviews and
OCR cleanup, and degrades to printed fallbacks when offline.

## Quick start

```
python genealogy.py member add --name "Jane Doe" --born 1950 --place "London" --parent "John Smith"
python genealogy.py member list --json
python genealogy.py member show "Jane Doe"
python genealogy.py tree --format ascii
python genealogy.py export-gedcom --file tree.ged
python genealogy.py interview --q "Tell me about your grandparents" --answer "My grandmother Mary was born in 1920 in Dublin"
python genealogy.py import-pending
python genealogy.py restore photo.jpg --out ./restored
python genealogy.py ocr scan.jpg --llm --run
```

Store: `~\.all-in-one-ai\family\` (override with `--store` or env
`FAMILY_STORE`). Layout: `members.json`, `pending.json`, `assets/`.

## Commands

- `member add/list/show` — people + parent-child edges, cycle-protected.
- `tree --format ascii|json` — render the family tree.
- `export-gedcom [--file out.ged]` — GEDCOM 5.5 (importable into real
  genealogy apps).
- `interview [--q Q] [--answer A]` — LLM-guided: extracts people/facts into
  `pending.json`; non-interactive `--answer` runs one round.
- `import-pending` — validate and commit pending facts.
- `restore <photo> --out DIR [--run]` — prints the GFPGAN → Real-ESRGAN →
  ImageMagick chain when tools are installed.
- `ocr <doc> [--out F] [--run] [--llm]` — tesseract OCR, optionally cleaned
  into structured notes by the LLM.

## Model

Cloud key in `.env` or local androidllm at `127.0.0.1:8080` — same router
as the other agents (`shared/`). Every LLM call is guarded.

## Tests

```
python -m unittest discover -s tests
```
