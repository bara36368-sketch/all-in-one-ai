# AI Genealogy - design notes

## Goal
A single CLI for the three chores of family research: restore old photos,
OCR old documents, and turn conversational answers into a family tree —
usable offline, with the LLM adding guided interviews and OCR cleanup when
a model is reachable.

## Architecture
```
members.json (people + parents/children edges)
    |
    +--> member add/list/show   (cycle-checked writes)
    +--> tree ascii|json        (roots -> descendants)
    +--> export-gedcom          (GEDCOM 5.5 INDI/FAM records)
    +--> import-pending         (commit pending.json facts)
pending.json                   (facts queued by interview/ocr --llm)
assets/                        (restored photos / ocr output)
```

## Design decisions
- **Tree model is minimal**: a dict of name -> {born, place, parents,
  children}. No IDs: names are keys (kept simple; the GEDCOM exporter
  assigns stable `@I<n>@`/`@F<n>@` ids by iteration order).
- **Cycle protection**: `ancestors()` walks parent links; adding a parent
  whose subtree already contains the child is rejected, as is self-parenting.
- **GEDCOM fidelity**: `1 NAME Given /Surname/`, `2 GIVN`/`2 SURN`,
  `1 BIRT` + `2 DATE`, and `1 HUSB`/`1 WIFE`/`1 CHIL` family records — the
  exact field layout most apps expect. `split_name()` falls back to `?`
  for single-word names.
- **Interviews are append-only**: the LLM extracts `member|...|` and
  `edge|...|` lines into `pending.json`; nothing is committed until
  `import-pending`, which validates (and skips invalid facts, keeping them
  pending). This makes the LLM a suggest-only participant.
- **Restore/OCR are orchestrators**: they detect `gfpgan`,
  `realesrgan-ncnn-vulkan` and `magick` via an injectable `which_fn`, print
  an exact command chain, and only `--run` executes it. No tools installed
  -> clear install hints instead of failure.
- **LLM is always optional**: every call is in try/except; failures print
  sample questions / manual-add hints. All tests run with no model and no
  network.

## Failure modes
- Corrupt store JSON -> treated as empty (with no crash).
- Cycle in `import-pending` -> that fact is skipped and stays pending.
- No restoration tool / no tesseract -> printed install guidance, rc=1.
- LLM down for interview/ocr -> offline fallbacks shown.

## Test coverage
- Store layout + members/pending roundtrip + corrupt-file recovery.
- Add, parent edges, self-parent and 2-level cycle rejection, ancestors.
- ASCII + JSON tree rendering, roots.
- GEDCOM exact lines (INDI NAME/GIVN/SURN/BIRT, FAM HUSB/WIFE/CHIL, HEAD/TRLR).
- Restore chain with 0/1/3 tools via injected which_fn.
- `parse_facts` member/edge/garbage handling.
- `import-pending` commits valid facts and skips invalid ones.
