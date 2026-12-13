# Architectural & Product Decisions

Append-only log. Read before changing any established design choice.

---

### 2026-12-13 — Clean Rewrite: Local-First End-to-End SIT Copilot (No API Keys, No Docker)
- **Decision:** Replace the legacy 3-disconnected-demos + offline-mock-eval repository with a single cohesive local-first SIT Copilot (`Scope & Specs -> Slim LangGraph Swarm -> Human Review -> Parallel Playwright Execution -> Evidence-Backed SIT Sign-Off Summary`).
- **Reason:** Eliminates ~65% bloated/self-referential scaffolding (850-line hardcoded SauceDemo policy, fake offline mock LLMs, regex-vs-regex chaos theater, Dockerfiles) so every file is readable, real, and genuinely connected end-to-end.
- **Rejected Options:** Patching the old 4-page dashboard; keeping paid API providers or Docker Compose when local `claude_code` and `agy` CLIs cannot run inside Docker.

### 2026-12-13 — Dual Local CLI Provider (`claude_code` + `agy`) with Configurable Role Pairing
- **Decision:** Implement `backend/app/core/cli_llm.py` wrapping both `claude -p` (`claude_code`) and `agy -p` (`agy`) behind a single LangChain-compatible `LocalCLIChat` adapter supporting structured JSON output (`--json-schema`), with per-run configurable provider and role models (`worker_model`, `reviewer_model`, `browser_model`, `signoff_model`).
- **Reason:** Both `claude.exe` and `agy.exe` are installed and authenticated via local subscriptions, support `--output-format json --json-schema`, and require zero paid API keys. Stripping API-key env vars for `claude_code` and writing schema files to temp files for `agy` keeps calls clean and safe on Windows.
- **Rejected Options:** Paid Gemini/OpenAI API keys; Ollama-only local models (weaker browser reasoning).

### 2026-12-13 — Generalized Any-URL Browser Agent + Parallel Execution + Dynamic Host Allowlist
- **Decision:** Delete `_decide_with_dom_policy` completely; run all browser tests through the LLM `Observe -> Decide -> Act -> Verify` loop with a generalized `dom_distiller.py` (works on any web app plus SauceDemo cards), dynamic per-run host allowlist derived from the target URL origin, fixed Luhn credit-card guardrails, and configurable `asyncio.Semaphore` parallel runners (`1..3`).
- **Reason:** Allows testing any user-supplied URL alongside the SauceDemo preset without maintaining site-specific scripts, while enforcing strict origin containment, step caps, loop detection, and runtime-only credential masking.
- **Rejected Options:** Hardcoding site-specific policies; allowing unrestricted cross-origin navigation.

### 2026-12-13 — Deterministic SIT Sign-Off Verdict Engine + Grounded LLM Narrative
- **Decision:** Compute `GO` / `CONDITIONAL_GO` / `NO_GO`, pass/fail/blocked counts, Requirement Traceability Matrix (RTM), and Defect Reports (with Playwright repro steps & screenshot paths) deterministically in Python from SQLite run results, then use a single CLI LLM call strictly for the executive summary and release risk commentary.
- **Reason:** Guarantees the sign-off decision can never be hallucinated or contradict real test failures while still producing crisp, paste-ready QA sign-off prose.
- **Rejected Options:** Letting the LLM decide `GO`/`NO_GO` freely from raw logs.

### 2026-12-13 — Sign-Off: All-Blocked Runs Are NO_GO; Dead Browser Settings Removed
- **Decision:** A run where every executed approved test is `agent_blocked` yields `NO_GO` (no real pass/fail evidence). `/execute` only runs approved test cases. Removed unused `BROWSER_HEADLESS`, `BROWSER_MAX_STEPS`, `BROWSER_DEFAULT_CONCURRENCY` settings (step cap stays fixed at `MAX_STEP_CAP=15`; concurrency/headless come per request).
- **Reason:** Prevents a GO-ish verdict with zero verified results, and prevents unapproved-case defects from silently bypassing the verdict; deletes config nothing reads.
- **Rejected Options:** Literal reading (all-blocked → `CONDITIONAL_GO`); wiring the dead settings into `/execute`.

### 2026-12-13 — Uncovered Requirements Cap Verdict at CONDITIONAL_GO
- **Decision:** Any requirement whose RTM status is `NOT_RUN` is listed as a coverage gap and caps the verdict at `CONDITIONAL_GO`; `GO` requires every requirement covered by an executed, passing test.
- **Reason:** Real smoke run (2026-12-13) returned `GO` while one requirement had no executed test — you can't sign off untested scope. User chose the stricter rule.
- **Rejected Options:** Per-approved-test-case gaps only (original Step 6.1 reading).

### 2026-12-13 — Swarm Visualizer as an Animated Beehive
- **Decision:** Replace the agent roster cards with `frontend/components/Hive.tsx`: pixel-art SVG bees per agent sit in Waiting / Working / Done / Failed hex hives around a crowned queen (the SIT run). Bees fly between hives on status change, working bees buzz, message lines follow both bees and fade, done pulses green, failed shakes. A replay timeline (first/prev/play/next/scrub/Live) replays `SwarmView.timeline` (agent_status + message events); a message card shows the latest message. Activity board and filmstrip are unchanged.
- **Reason:** User request after reviewing an animated mockup. Pure frontend: no extra LLM calls; the line-drawing frame loop runs only while a line is visible.
- **Rejected Options:** Stage-based hives; image sprites or new animation libraries (inline SVG + CSS + Web Animations API cover it).

## Frontend redesign: sidebar + step pages
- **Choice:** One client page with hash routing; each workflow step is its own page reached from a sidebar; hairline rows instead of cards; text-style native selects; warm light/dark tokens with amber reserved for selection/primary and terracotta for warnings (always with an icon).
- **Why:** Old single-scroll card layout gave no sense of place or order. Hash routing gives back button + deep links without router/Suspense plumbing. Native selects keep keyboard and screen-reader support.
- **Details:** Scope and Review autosave (debounced PATCH / replace-all PUT); steps past an in-flight stream stay locked so stale cases can't be saved over new ones; theme and default model pairing live in localStorage (never credentials). Contrast checked: text >= 4.5:1, control borders >= 3:1; decorative hairlines intentionally softer.

## Provider-wide effort control
- **Choice:** An "Effort" segmented row in the model picker (Settings defaults and per-run Scope) rewrites all four role models to the same model at that level: Claude Code `claude-<model>-5-5:<level>`, agy `<model>-<level>`, plus "Recommended" = the provider's default per-role mix for both. Claude ids are pinned to 5.5 rather than the `sonnet`/`opus` aliases so a CLI update cannot silently change the model. Models without that level (Haiku, Orchestrator, Carbon xhigh) keep theirs; differing roles show as no selection.
- **Why:** Effort is already encoded in model ids the backend understands, so no API or config change is needed; per-role dropdowns still override.
