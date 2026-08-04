# AI Photo Post-Prod - design notes

## Goal
A photographer's offline post-production helper: one pass that removes
duplicates, flags blurry shots, suggests per-file edits, and groups the
keepers into albums. Everything must run on stdlib alone because photo
pipelines often run on machines without pip-installable vision stacks.

## Architecture
```
cull(dir)   md5 exact-dupes + (size bucket, name similarity) near-dupes
            + blur proxy per image (PNG decode or JPEG size heuristic)
preset(dir) per-file edit table (exposure / contrast / white balance)
album(dir)  group by mtime-derived date, month, or source folder name
stats(dir)  counts, MB, duplicates, average blur proxy
```

## Design decisions
- **Blur proxy is the mean absolute difference between adjacent pixels.**
  Sharp images have high adjacent-pixel contrast; flat images score ~0.
  It is computed per scanline then averaged, so the same math function
  (`blur_proxy`/`adjacent_diff`) is tested directly on raw rows.
- **PNG decoder is deliberately tiny.** `decode_png` parses only IHDR,
  concatenates IDAT chunks, inflates once, and unfilters scanlines for
  filter 0 (None) and filter 1 (Sub). Filters 2-4 are skipped gracefully
  (row kept as-is) so a cull run never crashes on exotic files. Only
  8-bit grayscale (color type 0) is decoded; anything else raises a
  `ValueError` and the caller treats the file as unknown.
- **JPEGs never get a real decoder.** A file-size heuristic
  (`jpeg_estimate`) is used and explicitly labeled `(estimate)` in every
  report so the number is never mistaken for a real measurement.
- **Near-duplicates = same file size + similar name.** Same size is a
  cheap first bucket; name similarity (difflib ratio >= 0.8) then links
  e.g. `IMG_1234.JPG` vs `IMG_1234 (1).JPG`. Near-dupe candidates form
  connected components; the lexicographically-first member is kept.
- **Keep semantics:** `--keep N` keeps up to N members per duplicate
  group; `0`/absent means keep 1.
- **Tool detection is injectable.** `detect_magick(checker)` accepts a
  callable, so tests stub `True`/`False` and never run a real `magick`.
  An env var (`PHOTO_MAGICK=1`) is honored as an escape hatch.
- **Album mode copies** on `--apply` (safe) rather than moving.

## Failure modes
- Unsupported/truncated PNG: `decode_png` raises; `blur_score`/preset
  catch and degrade to `unknown`/defaults.
- Empty directory: `cull` reports "no images found", returns 0.
- `magick` absent: `--apply` prints a hint instead of commands.
- `--move-dupes` with no duplicates: nothing is moved, message printed.

## Test coverage
- md5 exact-dupe detection; size-bucket near-dupe; name-similarity floor.
- `blur_proxy` on generated flat-vs-noisy rows and `adjacent_diff` math.
- PNG decoder: 3x3 filter-0 PNG built in-test with zlib, filter-1 (Sub)
  unfiltering, and graceful skip of an unsupported filter.
- Cull plan counts, `--keep N`, `--move-dupes` actually relocating files.
- Album grouping by date/month/folder and `--apply` copying.
- Preset table shape, magick emission gated on injected detection.
- JPEG `(estimate)` fallback label; `stats` numbers.
