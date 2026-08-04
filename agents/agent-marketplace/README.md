# Agent Marketplace

A CLI registry for **Agent Cards** - JSON manifests describing AI agents
(name, description, category, tags, commands, version, author, repo). Works
fully offline on a single JSON index.

## Quick start

```powershell
python marketplace.py init
python marketplace.py add card.json
python marketplace.py list --category dev-tooling --tag git
python marketplace.py list --json
python marketplace.py show git-wizard
python marketplace.py search "rag"
python marketplace.py remove git-wizard
python marketplace.py validate card.json
```

## Registry location

Priority order: `--registry PATH`, then `AGENT_REGISTRY`, then
`~\.all-in-one-ai\marketplace\`.

```
python marketplace.py --registry .\my-registry init
```

## Card format

```json
{
  "name": "git-wizard",
  "description": "Reviews git history and writes clean commit messages.",
  "category": "dev-tooling",
  "tags": ["git", "review"],
  "commands": ["gitscan review", "gitscan log"],
  "version": "1.0",
  "author": "aria",
  "repo": "https://example.com/git-wizard"
}
```

Required fields: `name`, `description`, `version` (`MAJOR.MINOR` or
`MAJOR.MINOR.PATCH`). `add` refuses duplicates and invalid cards; `validate`
checks a card without adding it.

## Tests

```
python -m unittest discover -s tests
```
