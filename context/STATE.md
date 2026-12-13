# Current Project State — Handoff Checkpoint

> **Handoff Note:** Clean rewrite COMPLETE (Steps 1-8). `main` history pruned to a single fresh commit and force-pushed to `origin` (2026-12-13).

## Final Status 2026-12-13
- All checks green: `ruff check backend` clean, backend pytest 49 passed, `npm run lint` 0 problems, `npm run build` passes.
- Real end-to-end smoke run (SauceDemo preset, real `claude` CLI, 2 tests at concurrency 2) passed via `./start.ps1`: generate -> execute -> sign-off, screenshots load, 0 console errors.
- Verdict rules (see DECISIONS.md): NO_GO on any critical/high defect, 0 executed, or all executed blocked; CONDITIONAL_GO on medium/low defects, blocked or unexecuted approved cases, or any requirement with no executed test; GO otherwise.
- `backend/app/main.py` DI hooks: `get_db`, `get_retriever`, `get_llm_factory`, `get_artifacts_dir`, `get_agent_builder`. `/execute` runs approved cases only.
- Old pre-rewrite Docker containers (`qa-copilot-frontend`, `-backend`, `-qdrant`) were stopped (not removed). Remove with `docker rm` if no longer wanted.
- Smoke run `sit_f3cb90cdcf` remains in `storage/` + `artifacts/` (gitignored).
- Known limitation: `agy` gets the prompt via argv -> ~32K Windows command-line cap.
- Swarm visualizer is now an animated beehive (`frontend/components/Hive.tsx`, replay timeline over `SwarmView.timeline`); lint + build pass, checked headless on smoke run with 0 console errors.
- Optional future work: cancel button for long generate/execute streams (skipped as YAGNI).

## Agreed Product & Architecture Plan
- **Goal:** Lean, local-first **AI QA Copilot** covering the real end-to-end SIT lifecycle:
  `1. Scope & Specs (Any URL + SwagLabs demo preset; Pasted Markdown + Local Qdrant RAG)`
  → `2. Slim LangGraph Test-Gen Swarm (spec-analyst -> 3 parallel writers -> qa-reviewer -> max 1 targeted revision)`
  → `3. Human-in-the-Loop Test Case Editor (approve / skip / edit / add / delete)`
  → `4. Parallel Playwright Browser Execution (1..3 concurrent headless Chromium runners, live SSE + red-boxed WebP screenshots)`
  → `5. Evidence-Backed SIT Sign-Off Summary (deterministic GO / CONDITIONAL_GO / NO_GO + RTM + Defect Log + LLM executive narrative + Markdown copy/download)`
- **LLM Providers (NO paid API keys, NO Docker):**
  - Local subscription CLIs only: `claude_code` (`claude -p`) AND `agy` (`agy -p`).
  - Configurable per-run model pairing across 4 roles (`worker_model`, `reviewer_model`, `browser_model`, `signoff_model`).
  - Verified `agy -p` quirk (already handled in `backend/app/core/cli_llm.py`): `-p` requires the prompt attached after all other flags (`agy --model ... --output-format json --disable-slash-commands --json-schema <tmpfile> -p <prompt>`), returning `{"status": "SUCCESS", "structured_output": ...}`.
- **Browser Safety Rules (enforced on every run):**
  - Max step cap (`15`), state-action loop detection, per-run dynamic host allowlist locked to target URL origin (+ optional extra allowed hosts), fixed Luhn credit-card & payment field blocking, `<untrusted_page_data>` prompt-injection delimiters, and runtime-only password injection (`__TEST_PASSWORD__` → `[REDACTED]`, never persisted in SQLite or prompts).

---

## Completed Steps (Steps 1–5) — Verified Clean

- **Step 1 — Legacy Bloat Removed & Context Updated:**
  - Deleted `docker-compose.yml`, `.dockerignore`, `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/.dockerignore`, `frontend/AGENTS.md`, `evals/`, `data/eval/`, `docs/screenshots/`, `video/`, `video-claude/`, `backend/app/agents/chaos.py`, `backend/app/core/claude_code.py`, `backend/app/core/llm.py`, `backend/app/rag/qa_chain.py`, old `backend/tests/*`, and old `frontend/app/{agents,browser,rag}/`.
  - Updated `AGENTS.md`, `.env.example`, `.gitignore`, `backend/pyproject.toml`, `context/PROJECT.md`, `context/DECISIONS.md`, `context/OUTPUT.md`.
- **Step 2 — Local CLI LLM Layer & Async SQLite Store:**
  - `backend/app/core/config.py`: `CLIProvider` (`claude_code` | `agy`), `ModelPairingConfig`, `Settings`, `is_provider_available()`, `get_provider_catalog()`.
  - `backend/app/core/cli_llm.py`: Unified `LocalCLIChat(BaseChatModel)` supporting `claude -p` and `agy -p` (sync + async + `with_structured_output`), stripping vendor API key env vars so both CLIs strictly use local subscription logins.
  - `backend/app/core/db.py`: `SitDatabase` (`aiosqlite`) managing `sit_runs`, `test_cases`, and `test_executions` tables (never stores passwords).
- **Step 3 — Local Embedded Qdrant RAG:**
  - `backend/app/rag/schemas.py`: `RequirementSpec`, `RetrievedChunk`, `SearchRequest`, `SearchResponse`, `CustomSpecUploadRequest`, and `parse_pasted_spec()` (parses pasted Markdown into traceable `RequirementSpec` blocks).
  - `backend/app/rag/store.py`: Embedded on-disk `QdrantClient(path=...)` + lazy ONNX FastEmbed (`bge-small-en-v1.5`, `Qdrant/bm25`, `Xenova/ms-marco-MiniLM-L-6-v2`).
  - `backend/app/rag/ingest.py`: `ingest_corpus()` (200 synthetic SwagLabs docs in `data/corpus/`) + `ingest_custom_spec()` (user-uploaded Markdown specs).
  - `backend/app/rag/retriever.py`: `HybridRetriever` with `search()` and `retrieve_requirements()`.
  - `backend/app/rag/corpus_gen.py`: Trimmed legacy eval generator; now cleanly exposes `generate_demo_corpus()`.
- **Step 4 — Slim LangGraph Test-Gen Swarm:**
  - `backend/app/agents/schemas.py`: Target-agnostic `TestCaseDraft`, `WriterOutput`, `ReviewVerdict`, `merge_writer_outputs` keyed dict reducer, `SwarmState`, `WriterTask`.
  - `backend/app/agents/nodes.py`: `spec_analyst_node` (merges pasted spec + optional Qdrant RAG), `specialist_writer_node` (3 parallel dimensions: `happy_path`, `edge_boundary`, `negative_auth`), `qa_reviewer_node` (minimal real sanity checks + LLM review, max 1 targeted revision), `finalize_suite_node`.
  - `backend/app/agents/graph.py`: `build_test_gen_graph()` (`Send` fan-out) + `stream_test_generation()` emitting `swarm.agent_status`, `swarm.message`, and `swarm.completed` SSE events.
- **Step 5 — Generalized Parallel Playwright Browser Agent:**
  - `backend/app/browser/schemas.py`: `InteractiveElement`, `PageSnapshot` (generalized with `headings` + `visible_text_excerpt`), `BrowserDecision`, `StepRecord`, `BrowserRunRequest.from_test_case()`, `BrowserRunResult`.
  - `backend/app/browser/guardrails.py`: Fixed Luhn check (`_passes_luhn` without dead `or digits.isdigit()`), `allowed_hosts_for_url()` dynamic allowlist, `MAX_STEP_CAP=15`, `LoopDetector`, `wrap_untrusted_page_data`, `mask_sensitive_text`.
  - `backend/app/browser/dom_distiller.py`: Generalized DOM walker for any URL (headings, alerts, visible text excerpt, semantic card/row context, plus e-commerce inventory/totals when present) + Pillow red-boxed WebP screenshot capture.
  - `backend/app/browser/agent.py`: Pure LLM `PlaywrightBrowserAgent` (all 850 lines of legacy `_decide_with_dom_policy` deleted) + `stream_parallel_suite()` multiplexing `1..3` concurrent `browser-runner-N` workers with Swarm SSE events.

---

## Steps 6-8
Done — see Final Status above.

---

## Frontend redesign (2026-12-13)
- Rebuilt `frontend/` to the approved mockup: sidebar (runs + numbered steps 1-5 with lock reasons + Settings + health hints), one page per step (`components/steps/`: NewRun, Scope, Generate, Review, Execute, Signoff, Settings), Hive as slide-over dialog (`HiveDrawer.tsx`), hash routing (`#/new`, `#/settings`, `#/run/<id>/<step>[/<testCaseId>]`).
- Theme tokens in `app/globals.css` (warm ivory/charcoal, amber accent, terracotta warn), Geist via `next/font`, theme + default models in localStorage.
- Removed: RunSidebar, NewRunForm, TestCaseEditor, SignOffReportView, KnowledgeBasePanel, SwarmVisualizer.
- Checks: lint clean, build passes; headless check light/dark at 390/1440/1920 (no console errors, no h-scroll, bars aligned, Esc + focus return for Hive and mobile sidebar). Real SauceDemo run through the UI passed: stop/regenerate, edit + delete/undo autosave, 2 tests x2 runners (1 pass, 1 blocked), CONDITIONAL_GO sign-off, Copy Markdown, View evidence link.
- Fixed during checks: focus return after overlays close, Generate step locking after Stop, overlay wrappers adding a grid row that shrank the app height.
- Added provider-wide Effort control in the model picker (Claude Code: Default/Low/Medium/High/XHigh/Max; agy: Recommended/Low/Medium/High/XHigh), browser-tested on Settings.
- agy recommended models (backend default_models): writers Neon high, reviewer Neon high, browser Hydrogen medium, sign-off Neon medium.
- Claude models pinned to explicit 5.5 ids (claude-sonnet-5-5, claude-opus-5-5, claude-haiku-5-5; effort as `id:level`). Recommended (also backend + .env.example defaults): writers Sonnet 5.5 medium, reviewer Opus 5.5 high, browser Sonnet 5.5 medium, sign-off Sonnet 5.5 low. Effort control offers Recommended for both providers (no bare Default).
- Open: commit (not yet requested). Two test runs named "UI redesign smoke" were created by the smoke script.
