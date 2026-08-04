# Personal AI Agent

A cross-tool read layer: email, notes and calendar files land in one
searchable local inbox, with an optional LLM digest. Everything is local and
stdlib-only; the LLM is an add-on, never required.

Store layout (`~/.all-in-one-ai/inbox/` by default):

```
inbox/
  notes/      add --kind note
  mail/       add --kind mail
  calendar/   add --kind calendar
  digests/    digest output (YYYY-MM-DD.md)
  index.json  tf-idf index (doc term counts + df)
```

Override the store with `--store <dir>` or the `INBOX_STORE` env var.

## Quick start

```
python personal_agent.py add meeting-notes.md --kind note
python personal_agent.py scan ~/inbox-export --kind mail
python personal_agent.py search "quarterly budget" --k 5
python personal_agent.py today
python personal_agent.py digest --since 24h
python personal_agent.py stats
```

## Search

`search` ranks items by tf-idf: tokens are lowercased and punctuation is
stripped, each item keeps its term counts, the index stores document
frequencies, and idf is smoothed (`log((N+1)/(df+1)) + 1`). The item with the
highest term frequency for a query word ranks first.

## Digest

`digest` reads items touched within `--since` (default 24h, accepts `24h`,
`7d`, `30m`), asks the router for a short grouped digest and writes it to
`digests/YYYY-MM-DD.md`. If no LLM is reachable it degrades gracefully to a
grouped offline summary printed to stdout.

`today` lists items whose mtime is today, grouped by kind.

## Model

Cloud key in `.env` or local androidllm at `127.0.0.1:8080` - the same
`shared/` router used by the other agents.

## Tests

```
python -m unittest discover -s tests -v
```
