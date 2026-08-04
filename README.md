# All-In-One AI

Monorepo of AI agents, one module at a time. Built on battle-tested
foundations: the [androidllm](https://github.com/bara36368-sketch/androidllm)
local inference engine and the `opencode-server-bot` Telegram stack — proven
on real hardware (4 GB RAM, Helio G85, Termux).

## Modules

| Folder | Module | Status | What it is |
|---|---|---|---|
| `agents/polyglot/` | Polyglot AI Agent | working | Code expert in Python, TypeScript, Rust, Go, SQL: review, explain, generate, port |
| `agents/flaky-fixer/` | Flaky Test Fixer | working | Runs tests repeatedly, detects flaky tests, LLM diagnoses root cause and fixes |
| `agents/code-migration/` | Code Migration | working | Detects manifests + deps, plans breaking-change migration, applies with progress |
| `agents/legacy-converter/` | Legacy Converter | working | Ports COBOL/PHP4/VB6/Fortran/Perl/Classic ASP to modern languages |
| `agents/pyrust-port/` | Py → Rust Port | working | Static hotspot scan + LLM ports hot functions to Rust via PyO3 |
| `agents/borrow-tutor/` | Borrow Tutor | working | Explains Rust borrow-checker errors (offline KB) + LLM deep-dive |
| `agents/agent-marketplace/` | Agent Marketplace | working | CLI registry for Agent Cards (JSON manifests): add, search, validate, remove |
| `agents/rag-brain/` | Local RAG Brain | working | Offline knowledge OS: BM25/tf-idf retrieval over .md/.txt + grounded LLM answers |
| `agents/prompt-registry/` | Prompt Registry | working | Git-native prompt/agent/skill registry: versions, LCS diff, rollback, drift |
| `agents/cost-dashboard/` | AI Cost Dashboard | working | Free-quota tracking, usage log/report, provider catalog-change alerts |
| `agents/budget-calculator/` | LLM Budget Calculator | working | Inference time/cost estimator for Android/Termux (pure math) |
| `agents/private-ai-stack/` | Private AI Stack | working | Turnkey Ollama + Open WebUI + RAG scaffolder for private SMBs |
| `agents/code-scanner/` | AI-Code Scanner | working | Regex pattern DB + LLM deep-dive for security findings on AI-generated code |
| `agents/screen-to-code/` | Screen-to-Code | working | Multimodal LLM turns a screenshot/UI mock into code + technical spec |
| `agents/memory-layer/` | AI Memory Layer | working | Persistent cross-session memory (JSON store) for coding agents |
| `agents/video-upscaler/` | Video Upscaler | working | Legacy footage → 4K/8K orchestrator: ffmpeg + Real-ESRGAN command chains |
| `agents/audio-repair/` | Audio Repair | working | De-bleed + noise cleanup: highpass/de-ess/RNNoise/demucs pipeline planner |
| `agents/local-dubbing/` | Local Dubbing | working | Whisper → LLM translate → TTS → ffmpeg mux lip-sync dubbing pipeline |
| `agents/ai-3d-asset/` | AI 3D Asset | working | Text/photo → 3D: prompt expansion + Blender retopo/export scripts |
| `agents/photo-postprod/` | AI Photo Post-Prod | working | Auto-cull blur/duplicates, preset edits, album curation (stdlib PNG decoder) |
| `agents/soundtrack-gen/` | AI Soundtrack Gen | working | Per-scene music + SFX prompts with mood→bpm/tempo KB (Suno/Udio ready) |
| `agents/route-optimizer/` | Route Optimizer | working | VROOM/OR-Tools layer with offline greedy + 2-opt fallback for dispatch |
| `agents/adaptive-learning/` | Adaptive Learning | working | Spaced-repetition (SM-2) flashcards + LLM quizzing per subject |
| `agents/personal-agent/` | Personal AI Agent | working | Cross-tool read layer: notes/mail/calendar inbox + tf-idf search + digest |
| `agents/moderation-niche/` | AI Moderation Niche | working | Rule-based auto-moderation for Discord/Telegram + LLM second opinion |
| `agents/genealogy/` | AI Genealogy | working | Restore photos, OCR documents, GEDCOM export, LLM-guided interviews |

## Quick start

```
# point at a model: cloud key in .env, or local androidllm at 127.0.0.1:8080
cd agents/polyglot && python polyglot.py review path/to/file.py
python polyglot.py explain path/to/main.ts
python polyglot.py generate --lang rust --prompt "async file reader"
python polyglot.py port --lang go --from python path/to/service.py
python polyglot.py doctor

cd ../flaky-fixer && python flaky.py "pytest tests/" --iterations 10   # --fix
cd ../code-migration && python migrate.py --root . plan
cd ../legacy-converter && python legacy.py convert legacy/old.bas
cd ../pyrust-port && python pyrust.py port hotmath.py --out-dir ./out
cd ../borrow-tutor && python borrow.py tutor "error[E0382]: use of moved value"
cd ../agent-marketplace && python marketplace.py add card.json
cd ../rag-brain && python rag.py index ./notes && python rag.py ask "where are secrets stored?"
cd ../prompt-registry && python prompts.py add review-agent ./review.md
cd ../cost-dashboard && python cost.py log groq --tokens-in 8000 && python cost.py alert
cd ../budget-calculator && python budget.py estimate --params 3 --mem-gb 4
cd ../private-ai-stack && python stack.py init --out-dir ./my-stack
cd ../code-scanner && python scanner.py scan ./src && python scanner.py report ./src --llm
cd ../screen-to-code && python screentocode.py convert mock.png --lang html --out-dir ./out
cd ../memory-layer && python memory.py add user-preferences "loves async rust" --tags rust
cd ../video-upscaler && python video_upscaler.py plan old.mp4 --target 4k
cd ../audio-repair && python audio_repair.py plan podcast.mp3 --mode voice --dry-run
cd ../local-dubbing && python local_dubbing.py plan talk.mp4 --target-lang id
cd ../ai-3d-asset && python ai3d_asset.py scaffold ./blender-pipeline
cd ../photo-postprod && python photo_postprod.py cull ./photos --move-dupes ./dupes
cd ../soundtrack-gen && python soundtrack_gen.py cue --scenes "intro:0-10:epic,menu:10-30:calm"
cd ../route-optimizer && python route_optimizer.py solve --start "depot,-6.2,106.8"
cd ../adaptive-learning && python adaptive_learning.py quiz --subject python
cd ../personal-agent && python personal_agent.py add note.md --kind note && python personal_agent.py digest
cd ../moderation-niche && python moderation_niche.py check "join our telegram spam"
cd ../genealogy && python genealogy.py member add --name "Jane Doe" --born 1950
```

## Test suite

Every agent ships unit tests (network-free). From any agent folder:

```
python -m unittest discover -s tests
```

26 agents, 400+ tests, all green.

## Layout conventions

- Each agent is self-contained: own README, own tests, no cross-agent imports
  (share via small stdlib-only helpers under `shared/`).
- Stdlib-only or minimal deps, offline-friendly, no torch.
- Every agent keeps a `docs/` folder with design decisions.
- Model access goes through `shared/providers.py` (any OpenAI-compatible
  endpoint: cloud or local).

## Idea pool

All 26 collected ideas are built — every one of the 26 is now a working
agent in the modules table above (see each agent's README for details).
