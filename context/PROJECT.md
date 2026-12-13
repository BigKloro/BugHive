# QA-Copilot — Project Overview

## Goal
Build a lean, local-first **AI QA Copilot** that executes the real end-to-end System Integration Testing (SIT) workflow without paid API keys or Docker:
1. **Scope & Specs:** Point at any web application URL (or use the built-in SwagLabs `https://www.saucedemo.com` demo preset) and supply requirements via pasted/uploaded Markdown specs and/or local embedded Qdrant hybrid RAG search.
2. **Slim LangGraph Test-Gen Swarm:** Run 3 parallel specialist test writers (`happy_path`, `edge_boundary`, `negative_auth`) via LangGraph `Send` + 1 QA Reviewer with targeted single-writer revision (max 1 revision), streamed live to a Swarm-style visualizer.
3. **Human-in-the-Loop Review & Parallel Browser Execution:** Review, edit, or select test cases, then run them in parallel (1–3 concurrent headless Chromium runners) using a scratch-built Playwright `Observe -> Decide -> Act -> Verify` agent with annotated WebP screenshots and strict guardrails.
4. **Evidence-Backed SIT Sign-Off Summary:** Compute deterministic `GO / CONDITIONAL_GO / NO_GO` verdicts, Requirement Traceability Matrix (RTM), and screenshot-backed Defect Reports, paired with an LLM-authored executive summary exportable as Markdown.

## Tech Stack (Local-First, Zero Docker, Zero API Keys)
- **LLM Layer:** Unified local CLI adapter supporting `claude_code` (`claude -p`) and `agy` (`agy -p`) with configurable per-role model pairing (`worker`, `reviewer`, `browser`, `signoff`).
- **Backend:** Python 3.12, FastAPI (REST + SSE), Pydantic v2, SQLite (`aiosqlite`), LangGraph (`StateGraph` + `Send`), embedded Qdrant + FastEmbed ONNX (`bge-small-en-v1.5`, `bm25`, `ms-marco-MiniLM-L-6-v2`), Playwright (`playwright.async_api`), Pillow.
- **Frontend:** Next.js 16 (App Router, strict TypeScript, Tailwind CSS 4) — single unified SIT workspace with Run History sidebar, Model Pairing configurator, Swarm Visualizer, Human-in-the-Loop Test Case Editor, Parallel Browser Evidence Replay, and SIT Sign-Off Report exporter.

## How to Run and Test
- **Start locally (Windows PowerShell):** `./start.ps1` (starts FastAPI on `:8000` and Next.js on `:3000`).
- **Backend tests:** `$env:PYTHONPATH="backend"; .venv\Scripts\python.exe -m pytest backend/tests -v -c backend/pyproject.toml`
- **Backend lint:** `.venv\Scripts\ruff.exe check backend`
- **Frontend checks:** `cd frontend && npm run lint && npm run build`
