# Adaptive Learning

An AI tutoring / spaced-repetition practice agent built on the SM-2 algorithm
(the one behind Anki): cards live in boxes, passing reviews move a card up
with a growing interval, failing reviews reset it to the start.

Cards are stored as JSON at `~\.all-in-one-ai\learning\cards.json` (override
with `--store` or the `CARDS_STORE` env var). Everything except `quiz`'s LLM
call is fully offline; the quiz generator falls back to a built-in knowledge
base for `python`, `rust`, and `sql`.

## Quick start

```
python adaptive_learning.py new --q "What is the GIL?" --a "A mutex that limits one thread"
python adaptive_learning.py new --q "What is a lifetime?" --a "A borrow-checker label"
python adaptive_learning.py review --score 5
python adaptive_learning.py review --limit 5
python adaptive_learning.py schedule --json
python adaptive_learning.py stats
python adaptive_learning.py quiz --subject rust --count 3
python adaptive_learning.py import deck.csv
```

## SM-2 rules

- `score >= 4` → box +1, interval from the progression `1, 6, 21, 45, 90, ...`
  (past the progression it grows as `interval * ease`), ease updated
  (`+0.1 - (5-score)*(0.08 + (5-score)*0.02)`, clamped to `[1.3, 2.5]`).
- `score <= 3` → box reset to 0, interval 1 day.
- `review` without `--score` prompts interactively (score 0-5 per card).
- A card is due when its `due` date is today or earlier.

## Card model

`id`, `question`, `answer`, `box`, `interval_days`, `due` (ISO date),
`ease`, `created`.

## Tests

```
python -m unittest discover -s tests -v
```
