<p align="center">
  <img src="docs/logo.svg" width="112" alt="BugHive logo">
</p>

<h1 align="center">BugHive</h1>

<p align="center">
  <b>A local AI assistant for System Integration Testing (SIT).</b><br>
  It turns requirements into test cases, runs them in a real browser, and writes an evidence-backed sign-off report.
</p>

---

## What it does

BugHive runs on your own machine. It uses the `claude` (Claude Code) or `agy` (Antigravity) command-line tools you are already logged in to, so it needs no paid API keys and no Docker.

A test run goes through five stages:

| Stage | What happens |
|---|---|
| **1. Scope & specs** | Pick a target: one of the built-in demo presets ([SauceDemo](https://www.saucedemo.com), [Practice Software Testing](https://practicesoftwaretesting.com), [UI Testing Playground](http://uitestingplayground.com)) or any URL you supply. Paste requirements as Markdown, upload a PRD PDF, import from Jira, or pull extra context from a local Qdrant hybrid search index. |
| **2. Test generation** | A small team of AI agents (built with LangGraph) writes test cases. A spec analyst reads the requirements, three writers work in parallel (happy path, edge and boundary cases, negative and auth cases), and a QA reviewer checks their work. The reviewer can send one writer back for at most one revision. You watch this live in a visualizer. |
| **3. Human review** | Approve, skip, edit, duplicate, reorder, regenerate individual cases with AI, or add test cases before anything runs. |
| **4. Browser execution** | Approved tests run in headless Chromium, one to three at a time. A browser agent written from scratch on Playwright works in an *Observe → Decide → Act → Verify* loop and saves a screenshot of each step, with the element it acted on boxed in red. |
| **5. Sign-off report** | BugHive computes the verdict (`GO`, `CONDITIONAL_GO` or `NO_GO`), a Requirement Traceability Matrix and a defect log directly from the execution results. An LLM then writes a short executive summary from those facts only. Export as Markdown, 4-sheet Excel (`.xlsx`), `.csv`, Google Sheets, or Sign-Off & Evidence `.docx`/`.pdf`. |

### How the verdict is decided

The verdict is computed by code from the real test results, never by the LLM:

- **`NO_GO`** if any `critical` or `high` severity test found a bug, if no tests were executed, or if every executed test was blocked.
- **`CONDITIONAL_GO`** if there are only `medium` or `low` severity failures, if any approved test was blocked or not run, or if any requirement in scope has no executed test. Each such requirement is listed as a coverage gap.
- **`GO`** if every approved test ran and passed with 0 defects, and every requirement in scope is covered by at least one executed test.

If the LLM call for the executive summary fails, the report falls back to a plain summary generated from the same facts.

## Safety guardrails

The browser agent is driven by an LLM, so every run is limited:

- **Step cap.** A run stops after 15 steps by default; long forms can raise it per run to 25 or 40 (hard ceiling 40).
- **Loop detection.** The run is aborted if the agent repeats the same action on the same page state.
- **Host allowlist.** The browser may only load pages and resources from the target URL's host, plus any extra hosts you explicitly allow for that run. All other requests are blocked.
- **No payments.** The agent refuses to type anything that looks like a valid card number, fill payment fields (card number, CVV, IBAN and similar), or click buttons like "Pay now".
- **Prompt-injection delimiters.** Page text is passed to the LLM inside `<untrusted_page_data>` tags and treated as data, not instructions.
- **Password masking.** The LLM never sees real passwords. It writes a placeholder, the real password is filled in at action time, and logs show `[REDACTED]`. Login credentials you enter for a custom URL are used only for that run and are never saved.

## Prerequisites

- **Windows** with PowerShell (the launcher script is PowerShell; the backend and frontend themselves are cross-platform)
- **Python 3.12**
- **Node.js** (for the Next.js frontend)
- At least one of these CLIs, installed and logged in:
  - [Claude Code](https://docs.claude.com/en/docs/claude-code) (`claude`)
  - Antigravity CLI (`agy`)

## Setup

From the repository root:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e "backend[dev]"
.venv\Scripts\python.exe -m playwright install chromium

cd frontend
npm install
cd ..

Copy-Item .env.example .env   # optional: change the default provider and models
```

With [uv](https://docs.astral.sh/uv/) instead of `py` (uv venvs have no pip):

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -e "backend[dev]"
.venv\Scripts\python.exe -m playwright install chromium
```

To rebuild a stale venv, delete `.venv` and run the same steps.

`.env` holds only the provider choice, default model per role and local storage paths. There are no secrets to configure.

## Run

```powershell
./start.ps1
```

This starts the FastAPI backend on <http://localhost:8000> (API docs at `/docs`) and the web app on <http://localhost:3000>. Press **Ctrl+C** to stop both.

To run them yourself, use two terminals from the repository root:

```powershell
# Terminal 1: backend
cd backend; ..\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000

# Terminal 2: frontend
cd frontend; npm run dev
```

The backend allows browser requests only from `http://localhost:3000` and `http://127.0.0.1:3000`, so keep the frontend on port 3000. To point the frontend at a different backend address, set `NEXT_PUBLIC_API_URL` (default `http://localhost:8000`).

The first time you index specs or search them, FastEmbed downloads its ONNX models into `.fastembed_cache/`.

## Configuration

Settings come from environment variables or `.env` (see [`.env.example`](.env.example)):

| Setting | Meaning |
|---|---|
| `LLM_PROVIDER` | `claude_code` or `agy` |
| `WORKER_MODEL`, `REVIEWER_MODEL`, `BROWSER_MODEL`, `SIGNOFF_MODEL` | Default model for each role. Each run can override the provider and models in the UI. |
| `QDRANT_LOCAL_PATH`, `SQLITE_DB_PATH`, `FASTEMBED_CACHE_PATH` | Where local data is stored |
| `BUGHIVE_EXTRA_ORIGINS` | Extra frontend and backend URLs to accept, such as tunnels. Refused until `BUGHIVE_API_TOKEN` is set. |
| `BUGHIVE_API_TOKEN` | Optional, at least 24 characters. Every API request then needs `Authorization: Bearer <token>`; the UI asks for it once per tab. |

## Tests and checks

```powershell
# Backend tests (offline: fake LLMs, local HTML fixtures only)
$env:PYTHONPATH="backend"; .venv\Scripts\python.exe -m pytest backend/tests -v -c backend/pyproject.toml

# Backend lint
.venv\Scripts\ruff.exe check backend

# Frontend lint and build
cd frontend && npm run lint && npm run build   # PowerShell 7+
```

## Architecture

```text
┌───────────────────── Next.js workspace (:3000) ──────────────────────┐
│ Run history · new-run form · model pairing · swarm visualizer        │
│ test case editor · browser screenshot filmstrip · sign-off report    │
└──────────────────────────────┬───────────────────────────────────────┘
                               │ REST + Server-Sent Events
┌──────────────────────────────┴──── FastAPI (:8000) ──────────────────┐
│ rag/      embedded Qdrant: dense + BM25 hybrid search, reranker      │
│ agents/   LangGraph: spec analyst → 3 parallel writers → reviewer    │
│ browser/  Playwright agent: Observe → Decide → Act → Verify          │
│ signoff/  deterministic verdict, RTM, defects + LLM summary          │
│ core/     CLI LLM adapter (claude -p / agy -p), settings, SQLite     │
└───────┬──────────────────────┬───────────────────────┬───────────────┘
        │                      │                       │
  claude / agy CLI      storage/ (SQLite,        artifacts/ (WebP
  (your login)          Qdrant on disk)          step screenshots)
```

```text
backend/app/core/     settings, CLI LLM adapter, SQLite store
backend/app/rag/      demo corpus generator, ingest, hybrid retriever
backend/app/agents/   LangGraph test-generation graph and SSE streaming
backend/app/browser/  DOM distiller, guardrails, browser agent, parallel runner
backend/app/signoff/  deterministic verdict, RTM, Excel/Google Sheets, DOCX/PDF exports
backend/app/main.py   FastAPI routes
backend/scripts/      live multi-app benchmark & trajectory dataset export
backend/tests/        offline pytest suite
frontend/             Next.js workspace (strict TypeScript)
data/corpus/          200 synthetic SauceDemo requirement documents
```

## Limitations

- **Needs a logged-in CLI.** Test generation and browser execution call `claude` or `agy`. Without one you can still index and search specs, but you cannot generate or run tests.
- **Slow by design.** Every LLM call starts a CLI process, and the browser agent makes one call per step, so a single test can take a while.
- **No rule-based browser fallback.** Every browser action is chosen by the LLM, so results can vary between runs.
- **Short tests only.** The 15-step cap means long, multi-page flows may end as blocked rather than passed or failed.
- **`agy` runs one browser at a time.** Google may suspend Antigravity access for heavy automated use, so runs using `agy` are capped at 1 parallel browser runner (enforced by the backend) and the UI shows a warning. Prefer `claude_code` for browser tests and check Google's current Antigravity terms.
- **Prompt size limit with `agy`.** `agy` receives the prompt as a command-line argument, and Windows caps a command line at about 32K characters, so very large prompts (for example a browser step on a big page) can fail with `agy`. `claude` reads the prompt from stdin and has no such limit.
- **Strict host allowlist.** Sites that load scripts or styles from other domains (CDNs, login providers) may not work unless you add those hosts to the run.
- **No CAPTCHA or multi-factor login support.**
- **Single-user and local.** By default the API has no login and answers only on `localhost`. `BUGHIVE_API_TOKEN` adds one shared token for tunnel access, not user accounts: anyone holding it has full control.
- **Synthetic demo data.** The bundled requirement documents describe SauceDemo and were generated for this project.

## Versioning & License

See [CHANGELOG.md](CHANGELOG.md) for release notes (`v0.1.0`).

Licensed under [MIT](LICENSE). SauceDemo is a public demo site provided by Sauce Labs for practicing test automation; this project is not affiliated with Sauce Labs.
