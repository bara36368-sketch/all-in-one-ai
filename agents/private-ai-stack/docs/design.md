# Private AI Stack - design notes

## Goal
A turnkey scaffolder for a fully local AI stack (Ollama inference + Open
WebUI frontend + staged RAG docs) that a non-technical operator at a
regulated SMB can stand up in minutes. No data ever leaves the machine - the
compose file binds everything to localhost by default.

## Architecture
```
check      which(docker) + which(docker-compose)/`docker compose` plugin + which(ollama)
plan       render COMPONENTS -> ports/volumes text
init       write docker-compose.yml, .env.example, models.txt, README.md,
           scripts/start.sh, scripts/start.ps1, rag/ + scripts/ dirs
status     `docker compose ps` if docker present, else a clear message
rag-add    copy a doc into rag/ + usage hint
```
Every command is a pure function over templates; `init` is the only one that
writes to disk (and only into the user-provided `--out-dir`).

## Design decisions
- **Templates are plain strings, not files shipped with the module.** The
  agent is self-contained: one file, no assets to keep in sync. Tests assert
  on the template text directly (`compose_text`, `models_text`, `plan_text`).
- **Detection is injectable.** `cmd_check`/`cmd_status` take `which_fn` so
  tests never run real subprocesses. Docker Compose is "present" if either
  the `docker-compose` binary exists or `docker compose version` succeeds;
  that subprocess only fires when docker exists, so network-off tests stay
  deterministic.
- **`init` is refuse-by-default.** A non-empty target directory errors
  unless `--force`, so a careless run can't clobber an existing deployment.
- **`models.txt` is RAM-tiered.** `RAM_TIERS` maps device RAM to a curated
  GGUF list (4-bit), so a 4 GB phone gets 0.6-1B models while a 32 GB server
  gets 14B/70B. This mirrors the `budget-calculator` sizing story.
- **RAG is staged, not indexed.** `rag-add` copies the document into `rag/`
  and points the operator at `rag-brain` (the monorepo's offline retriever)
  so the stack and the knowledge OS compose cleanly.
- **`status` degrades to instructions.** No docker -> prints the exact
  command and returns 1 (a script can act on it); docker present -> runs
  `docker compose ps` and surfaces stdout/stderr.

## Failure modes
- Docker missing -> `status` returns 1 with instructions; `check` reports
  every tool's presence.
- `init` onto a non-empty dir -> refuses (exit 1) unless `--force`.
- `rag-add` with a missing file -> exit 1, nothing written.
- Compose subprocess fails -> message with exit 1, never a traceback.

## Test coverage
- plan: components/images/ports/volumes present, custom port, default port.
- init: all 6 files created; compose has both services and the right port
  mapping; overwrite refused without `--force`; `--force` overwrites; scripts
  contain the `up -d` command.
- models: tier selection (14b absent at 4 GB, present at 32 GB), pull hint.
- check: all-found, all-missing, `docker-compose` binary path.
- status: docker-missing message + exit 1.
- rag-add: stages file (custom and default `./rag`), missing-doc reject.
