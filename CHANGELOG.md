# Changelog

All notable changes to **BugHive** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-19

Security hardening, multi-role and API/DB-only testing, an English/Indonesian UI, and a LangGraph 1.x upgrade.

### Upgrade notes
- The backend now answers only on `localhost` and checks `Host`/`Origin`. To use BugHive through a tunnel, list its URLs in `BUGHIVE_EXTRA_ORIGINS` and set `BUGHIVE_API_TOKEN` (24+ characters); the UI asks for the token once per tab.
- Allowlist entries now carry ports: `host` allows ports 80/443, `host:port` allows only that port. A target on a non-default port is locked to it, so add other same-host ports as `host:port` under extra allowed hosts.
- Only local SQLite database files can be opened.
- Rebuild the backend venv from `backend/pyproject.toml` (the README has `py` and `uv` steps) to drop packages from removed extras.

### Security
- API access guard with Host/Origin checks and an optional bearer token (#24).
- Closed quoting bypasses in the read-only SQL guardrail (#25).
- Browser agent stays inside its host allowlist across requests, WebSockets and redirects (#26), with ports checked (#36).
- `agy` runs without file, shell and web tools (#27).
- Exports write data cells as text, not live formulas (#28).
- Only local SQLite database files can be opened (#29).
- Aliased DB secrets are masked, console errors redacted, and PDF reads bounded (#30).

### Added
- Deep API log capture and deterministic API assertions (#3).
- Selective execution, AI flow planner, 1k-case import and read-only guard (#4).
- Multi-role credentials with a session-collision guard (#5).
- Flexible step budget up to a hard ceiling of 40 (#6), with a warning when a test may exceed it (#33).
- `type_text`, upload fixtures and staging browser options (#7).
- Opt-in screenshot PII/password blur (#8).
- MySQL/SQL Server DB verifier and `api_only` execution mode (#9); import `api_only` cases from spreadsheets (#15).
- Cross-test shared context for sequential flows (#10); captured variables persist and seed reruns (#14).
- Token usage per run in the UI (#17).
- English/Indonesian UI switcher (#18–#21).
- Per-run toggle to mask the login username in API evidence, off by default (#34).
- GitHub Actions CI for backend and frontend checks, run manually (#35).

### Changed
- Upgraded `langchain-core` and `langgraph` to 1.x (#31).
- Domain terms such as Severity and Evidence stay in English in the Indonesian UI (#23).
- README documents `uv` venv setup (#37).

### Fixed
- Read-only mode: tighter auth allowance, GraphQL queries allowed (#11); HTTP `QUERY` and Cloudflare challenges allowed (#16).
- A second AI flow analysis is refused while one runs (#12).
- Flaky API log cap test and Sign-Off table overflow at 390px (#13).
- Generate step no longer bounces back to Scope when generation finishes (#22).
- Browser agent no longer loops on step history for multi-check goals (#32).

## [0.1.0] - 2026-12-13

Initial public release of **BugHive** — a local-first AI assistant for System Integration Testing (SIT) that turns requirements into test cases, executes them in headless Chromium, and produces deterministic, evidence-backed sign-off reports with zero paid API keys or Docker required.

### Added
- **Local CLI LLM Adapter:** Unified adapter for `claude` (Claude Code) and `agy` (Antigravity CLI) with configurable per-role model & effort pairing (`worker`, `reviewer`, `browser`, `signoff`).
- **Scope & Specs:**
  - Built-in demo presets (`SauceDemo`, `Practice Software Testing`, `UI Testing Playground`) plus custom target URL support.
  - Markdown spec input, PRD PDF extraction (`PyMuPDF`), optional Jira Cloud ADF story import, and embedded Qdrant hybrid RAG search (`bge-small-en-v1.5` + BM25 + cross-encoder reranker).
- **LangGraph Test-Generation Swarm & Hive Visualizer:**
  - Spec analyst → 3 parallel specialist writers (`happy_path`, `edge_boundary`, `negative_auth`) via `Send` → QA reviewer with targeted single-writer revision (max 1).
  - Live SSE-streamed Hive visualizer drawer showing agent state transitions.
- **Human-in-the-Loop Review:**
  - 50-step Undo/Redo, search & dimension/severity/requirement filters, duplicate, reorder, pre-execution Requirement Coverage panel, per-case AI regeneration, editable BA Spec Notes, and pre-execution `.xlsx`/`.csv` export.
- **Playwright Browser Agent & Site Memory:**
  - Scratch-built `Observe -> Decide -> Act -> Verify` loop with 1–3 parallel headless Chromium runners, annotated WebP step screenshots, DOM state/disabled/validation distillation, passive XHR/Fetch network tracking, and persistent SQLite `SitePlaybook` memory.
  - Strict safety guardrails: 15-step cap, state-action loop detection, per-run host allowlist, payment blocking, `<untrusted_page_data>` prompt-injection delimiters, and `[REDACTED]` password masking.
- **Deterministic Sign-Off & Exports:**
  - Code-computed `GO` / `CONDITIONAL_GO` / `NO_GO` verdicts, Requirement Traceability Matrix (RTM), and screenshot-backed Defect Log with LLM executive summary.
  - Export to Markdown, 4-sheet Excel (`.xlsx` with KPI formulas, chart, and `Note` sheet), UTF-8 `.csv`, Google Sheets (OAuth2 / Service Account), and Sign-Off & Screenshot Evidence `.docx`/`.pdf` documents.
- **Benchmarks & Trajectory Dataset:**
  - Live multi-app benchmark runner (`backend/scripts/benchmark_apps.py`) and preference-pair dataset exporter (`backend/scripts/export_learning_dataset.py`).
