# Private AI Stack

Turnkey scaffolder for a self-hosted **Ollama + Open WebUI + RAG** stack for
private SMBs (law firms, dental, medical) that can't send data to the cloud.
It generates the compose file, env template, model recommendations, start
scripts, and a `rag/` folder to stage documents.

## Quick start

```powershell
python stack.py check
python stack.py plan --port 8080
python stack.py init --out-dir .\my-stack --ram-gb 8
python stack.py status
python stack.py rag-add .\policy.pdf.txt
```

`init` writes:

- `docker-compose.yml` — `ollama` (port 11434) + `open-webui` (your `--port`)
- `.env.example` — port/host knobs
- `models.txt` — GGUF pulls recommended for your RAM tier (`--ram-gb`)
- `README.md` — quick start
- `scripts/start.sh` + `scripts/start.ps1` — `docker compose up -d`

`init` refuses to overwrite a non-empty directory unless you pass `--force`.
`status` runs `docker compose ps` only when docker is present; otherwise it
prints the command to run. All text templates - no network calls.

## Tests

```
python -m unittest discover -s tests
```
