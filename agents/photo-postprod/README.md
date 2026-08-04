# AI Photo Post-Prod

Auto-cull blurry/duplicate photos, emit preset edits, and curate albums for
photographers. Offline and stdlib-only: no LLM, no network, no image library.

Pipeline: **cull -> preset -> album -> stats**

## Quick start

```
python photo_postprod.py cull  C:\Photos\shoot --keep 1 --move-dupes C:\Photos\_dupes
python photo_postprod.py preset C:\Photos\shoot --auto
python photo_postprod.py preset C:\Photos\shoot --auto --apply      # magick commands
python photo_postprod.py album  C:\Photos\shoot --by month --apply
python photo_postprod.py stats  C:\Photos\shoot
```

## What it does

- **cull** — exact duplicates via md5; near duplicates via same file size +
  similar name. Each image gets a blur proxy: a tiny stdlib PNG decoder
  (zlib + struct, 8-bit grayscale, scanline filters 0 and 1) measures the
  mean absolute difference between adjacent pixels. JPEGs fall back to a
  file-size heuristic labeled `(estimate)`. `--move-dupes` relocates
  duplicates instead of just reporting them.
- **preset** — per-file recommended edits (exposure boost, contrast,
  white-balance hint) as a table or JSON. `--apply` emits ImageMagick
  `magick convert` commands when `magick` is detected (injectable, e.g.
  `PHOTO_MAGICK=1`).
- **album** — groups images into subfolders named `YYYY-MM-DD` (date),
  `YYYY-MM` (month), or the source folder name. `--apply` copies files in.
- **stats** — file counts by extension, total MB, duplicate count, average
  blur proxy.

## Notes

- `preset --auto` is required to compute the table (kept explicit).
- Duplicate groups keep 1 copy by default; `--keep N` keeps up to N.
- Detectors (`magick`, `ffmpeg`/`sox`) are injectable so tests never touch
  the real toolchain.

## Tests

```
python -m unittest discover -s tests -v
```
