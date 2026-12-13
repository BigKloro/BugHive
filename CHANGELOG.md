# Changelog

All notable changes to **QA-Copilot** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-13

Initial public release of **QA-Copilot** — a local-first AI assistant for System Integration Testing (SIT) that turns requirements into test cases, executes them in headless Chromium, and produces deterministic, evidence-backed sign-off reports with zero paid API keys or Docker required.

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
