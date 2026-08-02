# Design: AI Legacy Converter

Status: implemented (module 4 of all-in-one-ai)

## Goal

Make legacy-to-modern porting a repeatable, test-backed workflow for
enterprise codebases (banks, insurance, government) that still run COBOL,
VB6, PHP4, FORTRAN, Perl, and classic ASP.

## Decisions

### 1. Extension-based legacy detection
- Deterministic mapping from file extension to legacy language. Modern
  extensions (py/go/ts/rs/js) are explicitly NOT legacy, so the tool never
  tries to "convert" a modern file.

### 2. Strict porting contract in the system prompt
- "Preserve behavior exactly, including edge cases and error handling" -
  this is what makes a port trustworthy, and it is the main failure mode of
  naive LLM conversions.
- "Idiomatic target, never a 1:1 transliteration" - the output must be
  maintainable by the receiving team.
- "Every converted file includes equivalent tests" - the tests are the
  safety net that the port behaves like the original.

### 3. Fenced-block extraction (legacy.py: extract_code)
- The LLM returns two fenced blocks: main code and tests. `convert` splits
  them into `<name>.<ext>` and `<name>_test.<ext>`. If no fences come back,
  the whole text is treated as the module (still written, never lost).

### 4. batch mode for real codebases
- `batch` walks a directory, converting every legacy file. Real migrations
  involve hundreds of files; single-file convert is for validating the
  approach.

## Roadmap

- Compile/typecheck the produced output automatically when a toolchain is
  present (go build, tsc, python -m py_compile).
- A `--verify` mode that runs the original tests (if runnable) and the new
  tests and compares results.
- Per-language templates for common structures (COBOL paragraphs, VB6 forms).
