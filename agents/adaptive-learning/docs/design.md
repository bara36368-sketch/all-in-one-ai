# Adaptive Learning - design notes

## Goal
A zero-infrastructure spaced-repetition tutor: SM-2 review scheduling with an
optional LLM question generator that never blocks the core loop when the
network or a model key is missing.

## Architecture
```
new       add a card at box 0, due today
review    list due cards -> apply SM-2 -> persist (interactive or --score)
schedule  due-today count, per-box distribution, next 7 days workload
stats     total cards, average ease, box distribution
quiz      LLM-generated Q/A with built-in KB fallback (python/rust/sql)
import    batch add from CSV (question,answer)
```

## Design decisions
- **SM-2 with a capped progression.** `DEFAULT_INTERVALS = (1, 6, 21, 45, 90)`.
  Passing reviews step through that list; once a card outgrows it, the
  interval becomes `round(interval_days * ease)`, which is why a deep box
  card's interval grows by its ease factor. Ease is clamped to `[1.3, 2.5]`
  so it cannot drift into nonsense. Failing (score <= 3) resets box to 0 and
  interval to 1 day.
- **Due date as an ISO string.** `due <= today` compares lexicographically
  and is timezone-free; `today()`/`add_days()` are pure `datetime.date`.
  This makes the "past vs future" behaviour trivially testable.
- **`review(store, score=None)`**: when `score` is given it is applied to
  every due card non-interactively (scripting + tests); otherwise it prompts
  per card with `input()`. Persist happens once, after all reviews.
- **Corrupt store never crashes.** `load_cards` catches `ValueError`/`OSError`,
  prints a warning to stderr, and returns `[]`. A non-list JSON document is
  treated the same way.
- **Quiz degrades gracefully.** `quiz(subject, count, router)` tries the LLM
  only when a router is supplied, and any exception or empty answer falls
  back to `quiz_from_kb`. The built-in KB has 5 curated Q/A pairs per subject
  for `python`, `rust`, `sql`; unknown subjects yield `[]` (CLI prints a hint
  and returns 1).
- **CSV import skips blanks and a `question,answer` header row.**
- Reuses `shared/` router: 5 cloud defaults + androidllm fallback, guarded so
  CLI `quiz` still runs with a `None` router if building it fails.

## Failure modes
- No model key / local server down: `quiz` silently uses the KB.
- Garbage or missing store: warning + empty list, all commands still run.
- `review` with an empty deck: prints `0 card(s) reviewed`, exit 0.
- Unknown quiz subject: exit 1 with a hint.

## Test coverage
- SM-2 math: score 5 promotes box + doubles/grows interval; score 3 resets
  box 0 / interval 1; deep boxes grow by ease.
- Due-date logic: past due listed, future not, `is_due` with a ref date.
- Persistence: review writes box changes back; CLI `review --score` is
  non-interactive.
- Schedule: due-today count, box distribution, next-7-days per-date counts,
  JSON CLI shape.
- Import: CSV with header/blank/answer-less lines; CLI roundtrip.
- Quiz: KB fallback for python/rust/sql, count cap, unknown subject, LLM
  failure fallback, LLM success path, CLI output.
- Stats: empty store, box distribution + avg ease.
- Store: corrupt JSON -> empty + warning, non-list JSON -> empty, `new` CLI.
