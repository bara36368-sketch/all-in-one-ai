# AI Moderation Niche

Auto-moderation for small Discord/Telegram/forums in local languages: an
offline regex rules engine that scores every message, maps the total to a
PASS / WARN / FLAG verdict, and optionally asks an LLM for a second opinion.
Stdlib only; the LLM is optional.

Rules file (`~/.all-in-one-ai/moderation/rules.json` by default):

```json
{
  "categories": {
    "spam":           [{"pattern": "\\bbuy now\\b", "weight": 2}],
    "toxicity":       [],
    "nsfw":           [],
    "personal-info":  [],
    "off-topic":      []
  }
}
```

Override with `--rules <file>` or the `MOD_RULES` env var. Verdict thresholds:
total score **>= 3 -> FLAG**, **>= 1 -> WARN**, else PASS.

## Quick start

```
python moderation_niche.py seed
python moderation_niche.py check "buy now!! click here" --json
python moderation_niche.py scan ./messages --ext txt
python moderation_niche.py train --add "\\bfree crypto\\b" --category spam --weight 2
python moderation_niche.py train --remove "\\bclick here\\b"
python moderation_niche.py judge "you are a worthless fool"
python moderation_niche.py action FLAG --apply
```

## Scoring

For each category, score = sum of weights of matched patterns (regex,
case-insensitive). Output lists per-category scores plus every matched
pattern with its character positions. The verdict maps to an action:

- PASS -> approve (allow through)
- WARN -> hold (queue for human review)
- FLAG -> delete + report to admins

`action` shows that mapping; `--apply` is a stub that prints the action
without making real changes.

## Model

`judge` asks the router for a label + reason + confidence. On LLM failure it
prints `LLM unavailable` and falls back to the rule-based verdict. Cloud key
in `.env` or local androidllm at `127.0.0.1:8080` - the same `shared/` router
as the other agents.

## Tests

```
python -m unittest discover -s tests -v
```
