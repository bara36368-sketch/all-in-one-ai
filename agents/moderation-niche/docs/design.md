# AI Moderation Niche - design notes

## Goal
Cheap, offline, transparent moderation for small communities that post in
local languages. A deterministic rules engine gives consistent verdicts and
an audit trail of which patterns matched where; the LLM is a second opinion,
not a dependency.

## Architecture
```
seed                 write a starter rules file (never overwrites an existing one)
check <text> [--json] score per category, verdict PASS/WARN/FLAG, matches+positions
scan <dir> [--ext]   check every file, print a summary table + verdict counts
train --add/--remove mutate rules.json (persist), --add upserts by pattern
judge <text>         LLM label/reason/confidence, rule-based fallback
action <verdict>     approve/hold/delete mapping table, --apply stub
```

## Design decisions
- **Regex + weights, not NLP.** Suited to local-language moderation where
  curated keyword patterns are maintainable and explainable. Case-insensitive
  matching so regional casing variants hit the same rule.
- **Score = sum of weights of matched patterns, once per pattern.** A pattern
  that matches ten times adds its weight once - blast radius is about *what*
  matched, not *how often*, avoiding one spammy phrase dominating a message.
  Positions are still reported for every occurrence.
- **Flat thresholds over the total.** `>= 3 -> FLAG`, `>= 1 -> WARN`, else
  PASS. Simple, tunable by editing weights rather than per-category logic.
- **train --add upserts**: the same pattern in the same category updates its
  weight instead of duplicating; `--remove` deletes across all categories.
- **Corrupt/missing rules degrade to empty rules** (everything PASS) rather
  than crashing the bot.
- **Bad regexes are skipped at compile time** so a hand-edited rules file
  cannot take the engine down.
- **judge is fully guarded**; any LLM/router failure prints the rule-based
  verdict. No live calls are made in tests (build_router is monkeypatched).

## Failure modes
- No rules file yet: empty categories, everything PASS.
- Bad JSON / bad regex in rules: recovered or skipped with defaults.
- LLM unreachable: offline rule-based verdict, exit 0.
- Missing scan directory: error, exit 1.

## Test coverage
- Scoring math (weights summed once per matching pattern), case-insensitivity.
- Thresholds -> PASS/WARN/FLAG boundary values.
- JSON output shape; empty text passes.
- seed writes a valid file and never overwrites.
- train add/update/remove persist to disk.
- scan per-file verdicts and extension filtering.
- judge LLM-failure fallback (monkeypatched build_router).
- action mapping + --apply stub; unknown verdict raises.
- Missing/corrupt rules recovery; bad regex skipped; env/flag resolution.
