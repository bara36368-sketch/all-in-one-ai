# Idea pool — 26 collected ideas

All 26 ideas below are built. Each became its own agent under `agents/`;
see the modules table in the root README.

## AI Dev Tooling
- **7. AI-Code Scanner (BUILT)** — vulnerability scanner for AI-generated code, human-language findings (Veracode: 45% of AI code has >=1 vuln).
- **11. Screen-to-Code (BUILT)** — whiteboard screenshot / UI mock → code & technical spec; open-weight multimodal models make it feasible.
- **15. AI Memory Layer (BUILT)** — persistent cross-session memory for coding agents (opencode/Claude Code), simpler than Mem0/Letta.
- **21. AI Code Migration (BUILT)** — auto dependency upgrade + framework/language migration with breaking-change handling + tests.
- **22. AI Flaky Test Fixer (BUILT)** — detect + root-cause fix for flaky tests automatically.
- **23. AI Legacy Converter (BUILT)** — port COBOL/PHP4/VB6 → modern with tests (enterprise banks/insurance).
- **26. Polyglot AI Agent (BUILT)** — expert in Python, TypeScript, Rust, Go, SQL; review/explain/generate/port.

## AI Infra
- **1. Agent Marketplace (BUILT)** — registry for Agent Cards (OpenAgents CLI + daemon, GNAP spec-without-CLI gap).
- **2. Local RAG Brain (BUILT)** — personal knowledge OS, offline 1B–4B GGUF on-device (LiteRT-LM 10x faster than llama.cpp on Android).
- **3. Prompt Registry (BUILT)** — CLI-first + git-native prompt/agent/skill registry with drift detection & rollback for opencode.
- **4. AI Cost Dashboard (BUILT)** — track remaining free quota per provider + catalog-change alerts + dual-homing (open-weight on 2+ providers).
- **5. LLM Budget Calculator (BUILT)** — inference time/cost for Android/Termux (NPU 100 TOPS, bandwidth-limited), no existing tool.
- **13. Private AI Stack (BUILT)** — turnkey Ollama + Open WebUI + RAG bundle for regulated SMBs (law firms, dental, medical) that can't send data to cloud.

## AI Media
- **9. Video Upscaler (BUILT)** — web-based legacy footage → 4K/8K restoration (demand +40% H1 2026; Topaz = desktop pro, expensive).
- **10. Audio Repair (BUILT)** — de-bleed + noise cleanup for podcasters (iZotope RX = $400+).
- **14. Local Dubbing (BUILT)** — hyperlocal-language lip-sync dubbing for local creators (HeyGen enterprise-priced).
- **17. AI 3D Asset (BUILT)** — text/photo → 3D for e-commerce product shots & game assets.
- **18. AI Photo Post-Prod (BUILT)** — auto-cull blur/duplicates + preset edit + album curation for photographers.
- **20. AI Soundtrack Gen (BUILT)** — per-scene music + SFX for indie devs & video creators (mood/tempo control).

## AI Verticals
- **6. Route Optimizer (BUILT)** — vertical UX layer over VROOM/OR-Tools for local service dispatch (dog walker/cleaning) via Telegram/WhatsApp.
- **8. Adaptive Learning (BUILT)** — AI-augmented tutoring / adaptive practice for specific skills (not generic course platforms).
- **12. Personal AI Agent (BUILT)** — cross-tool read layer (email+notes+calendar), underreported category.
- **16. AI Moderation Niche (BUILT)** — auto-moderation for small Discord/Telegram/forums in local languages.
- **19. AI Genealogy (BUILT)** — restore old photos + OCR old documents + family tree from conversations.

## AI Coding per-language
- **24. Py→Rust Port (BUILT)** — auto-port slow Python modules to Rust with wrapper + before/after benchmark.
- **25. Borrow Tutor (BUILT)** — explain Rust borrow-checker errors + alternative fixes (rustc messages are cryptic).

## Not selected (still valid, not added)
Offered and declined this round: Video Upscaler variants, Audio variants, agent debugger, contract reviewer, health-report AI, private on-device AI, HR screening, content repurposing, regulatory monitor, vendor risk monitor, vertical AI analyst, pharmacy, after-hours receptionist, agent eval layer, podcast clipper, vertical meeting AI, insurance AI, funeral-home AI, accessibility AI, agriculture AI, data cleaner (no-code), travel agent, finance categorizer, interior design, construction takeoff, literature digest, feedback-to-roadmap, game NPC, playtesting, speaking partner, meal planner, interview coach, lecture notes, sports highlights, audiobook, pet care, free-tier coding router, CPU-only coding stack, termux coding rig, free coding benchmark, and various per-language tools.

Preference: AI-focused, no real estate, topics must not repeat once discussed.
