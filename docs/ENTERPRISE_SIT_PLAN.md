# BugHive — Enterprise SIT Readiness Plan

This document captures the phased engineering plan for scaling **BugHive** from small/medium single-role web test suites to large, multi-role enterprise System Integration Testing (SIT) workbooks (300–1,000+ test cases), while staying **100% local-first** (no Docker, no paid API keys, no hardcoded site scripts, deterministic Sign-Off from real execution artifacts).

```mermaid
flowchart LR
    P1["Phase 1: Done\nScale Import · 4-Mode Picker\nAI Flow + Triage · Sequential\nRead-Only Guard"] --> P2A["2A: Multi-Role Auth\n& Session Collision"]
    P1 --> P2B["2B: Step Budget\n& Anti-Duplicate Guard"]
    P1 --> P2C["2C: SPA Ergonomics\nTypeahead · File Upload"]
    P2A --> P2F["2F: Cross-TC Context\n(Sequential Data Passing)"]
    P2B --> P2D["2D: Screenshot PII Blur\n& Staging Context"]
    P2C --> P2D
    P1 --> P2E["2E: MSSQL / MySQL DB\n& API-Only Checks"]
```

---

## Phase 1 — Selective Execution, AI Flow Planner, Scale Import & Read-Only Guard (`COMPLETED`)

### Delivered Capabilities
- **Scale Spreadsheet Import (`1,000` TCs / `5,000` rows):**
  - Raised parser caps in `backend/app/signoff/import_sheet.py`.
  - Preserved `category` (e.g., `Functional`, `Integration`, `Security`, `Regression`) separately from `dimension` (`test_cases.category` in `backend/app/core/db.py`, editable in `frontend/components/steps/Review.tsx`).
  - Deduplicated story ID aliases across `RTM` sheets, `-- KEY: Title --` dividers, and reference columns so `By Story` stays clean.
  - Added opt-in **"Uncheck test cases already marked Passed in spreadsheet"** toggle (default `OFF`) in `frontend/components/ImportTestCasesModal.tsx`; Sign-Off verdicts remain 100% computed from real BugHive executions.
- **Opt-in AI Flow & Automability Analyzer:**
  - `backend/app/agents/flow_analyzer.py` + `GET /api/runs/{run_id}/flows/estimate` (0 tokens) + `POST /api/runs/{run_id}/flows/analyze` (`reviewer_model`).
  - Automatic prompt chunking + merge pass for large suites (respecting Windows `agy` argv limits).
  - Persisted on `sit_runs.flow_analysis_json` with a SHA-256 approved-case fingerprint to surface staleness without auto-calling the LLM.
  - Inline token/quota disclaimer banner before clicking **Analyze flows with AI** (never auto-runs).
  - Per-case automability triage tags (`ui_ready`, `needs_db`, `multi_role`, `manual_review`) + 1-click **Select UI-ready only**.
- **4-Mode Selective Execution & Read-Only Guard:**
  - `frontend/components/steps/Execute.tsx`: `All` (0 tokens) | `By Story` (0 tokens) | `By Category` (0 tokens; facet switcher for `Category / Type`, `Dimension`, `Severity`, `Persona`) | `AI Flow`.
  - Multi-select expandable group cards, per-TC checkboxes, quick status filters (`All approved`, `Not run only`, `Failed & blocked`), and post-partial-run batch picker so suites can be executed incrementally without overwriting earlier results.
  - Sequential execution order (`execution_order="sequential"` default for AI Flows, preserving exact `test_case_ids` order) + optional `stop_on_failure` switch (default `OFF`).
  - Optional `readonly_mode` in `backend/app/browser/agent.py` that aborts non-`GET`/`HEAD`/`OPTIONS` mutations (keeping login/auth endpoints allowed) and records blocked writes in `deviation_notes` and `network_summary`.

### Verification Baseline
- `ruff check backend`: clean.
- `pytest backend/tests`: **205 passed** (including `backend/tests/test_flow_and_selective_exec.py`).
- `frontend`: `npm run lint`, `npx tsc --noEmit`, `npm run build` clean.
- Headless Playwright UI verification: passed in `light` and `dark` themes across `390px`, `1440px`, and `1920px` viewports with 0 console/page errors and 0 horizontal overflow.

---

## Phase 2 — Enterprise Browser Runner, Multi-Role Auth, Privacy & Multi-Engine Verification (`PLANNED`)

Each milestone below is designed to ship independently as a small, verifiable PR while keeping BugHive generic and domain-agnostic.

### Milestone 2A — Multi-Role Runtime Credential Pool & Session-Collision Guard (`COMPLETED`)

> Shipped: `ExecuteRequest.role_credentials` (runtime only, `SecretStr`), persona-matched login, `__ROLE_PASSWORD:<role>__` sentinel, `reset_session` action, and generic session-collision detection: a password field back on the login path after a successful login, without a logout click, `reset_session` or navigation, gives 1 warning + re-login, and the 2nd one blocks as `session_collision`. Execute shows a **Role logins** table (detected personas + added roles). Tests: `backend/tests/test_multi_role_session.py`.
**Problem:** Enterprise SIT workflows involve multiple roles (e.g., Maker, Reviewer, Approver, Auditor) across a run—and often require logging out of Role A and logging into Role B inside a single end-to-end test case. Concurrent runners sharing one account can also trigger forced logouts on single-session apps.

**Scope:**
- **Backend contracts (`backend/app/main.py`, `backend/app/browser/schemas.py`):**
  - Extend `ExecuteRequest` with optional transient `role_credentials: list[RoleCredentialIn]` (`role`, `username`, `password: SecretStr`), keeping backward compatibility with single `login_username`/`login_password`.
  - Never persist credentials to SQLite, logs, screenshots, or LLM prompts; expose only role names + usernames to the browser LLM and inject secrets via role-scoped sentinels (`__ROLE_PASSWORD:<role>__`).
- **Browser Agent (`backend/app/browser/agent.py`):**
  - Match `request.persona` to the credential pool automatically, and allow switching accounts mid-test when test steps require another role (via standard logout/login UI or clearing cookies/storage on explicit `reset_session` action).
  - Add **session-collision detection**: if an authenticated test unexpectedly redirects back to the login URL after login already succeeded, allow at most **1** re-login retry; on a second unexpected logout, stop immediately as `agent_blocked` (`failure_reason="session_collision"`) with a clear `blocker_action_needed` message recommending sequential (`×1`) execution or separate test accounts.
- **Frontend (`frontend/components/steps/Execute.tsx`):**
  - Auto-detect distinct personas present in the selected batch and render a compact transient **Role credentials** table (role label, username, password input cleared immediately on submit).

**Acceptance Criteria:**
- Single-role and multi-role credential pools work in parallel and sequential runs; secrets are `[REDACTED]` across trajectory, evidence, network logs, and SQLite.
- Forced double logout triggers `session_collision` immediately instead of burning remaining steps.

---

### Milestone 2B — Flexible Step Budget & Anti-Duplicate-Data Guardrails (`COMPLETED`)

> Shipped: `max_steps` default 15, per-run override 25/40, hard ceiling 40 (`MAX_STEP_CAP`, `ExecuteRequest.max_steps` rejects >40, `from_test_case` clamps). Duplicate-data discipline added to the browser system prompt. Execute has a **Max steps per test** selector; the model-call estimate and live "step X of N" use it (step events now carry `max_steps`). AGENTS.md rule updated (user-approved).
**Problem:** Multi-screen enterprise wizards (8–12 screens + login + review/submit) exceed the current fixed `MAX_STEP_CAP = 15`. In addition, naive retry loops can create unwanted duplicate drafts in staging environments where drafts cannot be deleted.

**Scope:**
- **Guardrail Rule Update (`AGENTS.md`, `backend/app/browser/guardrails.py`, `backend/app/browser/schemas.py`):**
  - Confirm with the user before relaxing the default `15` cap in `AGENTS.md`: keep `15` as the default `max_steps`, while allowing an explicit per-run override up to a hard ceiling (e.g., `40`) for long multi-step forms.
  - Keep `LoopDetector` strict (3rd identical state-action repetition aborts).
- **Prompt & Execution Discipline (`backend/app/browser/agent.py`):**
  - Add explicit guidance to `_SYSTEM_PROMPT`: prefer existing test records when preconditions allow, modify invalid field inputs in place rather than starting a brand-new draft, and stop creating new records after at most 2 failed submission attempts.
- **Frontend (`frontend/components/steps/Execute.tsx`):**
  - Add a `Max steps per test` selector (`15` default, `25`, `40`) and update the action bar's estimated max model-call calculation accordingly.

**Acceptance Criteria:**
- Default runs remain capped at `15`; higher caps (`25`/`40`) are clamped server-side at `40` and reflected in live progress (`step X of N`) and cost estimates.

---

### Milestone 2C — SPA Form Ergonomics (`type_text`, Typeahead, `upload_file`) & Staging Context (`COMPLETED`)

> Shipped: `type_text` (`press_sequentially`, delay 35 ms) and `upload_file` (`set_input_files`) actions. File inputs are surfaced even when visually hidden. Per-run fixtures API (`GET/POST /api/runs/{id}/fixtures`, `DELETE /api/runs/{id}/fixtures/{name}`) with name sanitizing, traversal rejection, 10 MB / 20-file limits; stored under `artifacts/<run_id>/fixtures/` (deleted with the run) instead of `storage/fixtures/`. Only bare filenames reach the LLM. Opt-in `ignore_https_errors` and `full_page_screenshots`; viewport stays 1280×800. Tests: `backend/tests/test_spa_ergonomics.py`.
**Problem:** Modern SPA/React apps frequently gate submit buttons on `keydown`/`input` events (breaking instant `locator.fill()`), rely on async typeahead/autocomplete boxes, use custom date pickers, require Excel/CSV file uploads, and run on staging servers with self-signed TLS certificates.

**Scope:**
- **New Browser Actions (`backend/app/browser/schemas.py`, `backend/app/browser/agent.py`, `backend/app/browser/dom_distiller.py`):**
  - `type_text`: uses Playwright `locator.press_sequentially(value, delay=35)` for inputs that require real keystrokes (including async typeahead search fields).
  - `upload_file`: uses Playwright `locator.set_input_files(staged_path)` on `<input type="file">` (including hidden inputs associated with an upload button/label).
  - Surface `<input type="file">` elements cleanly in `dom_distiller.py` so the LLM can target them reliably.
- **Safe File Staging (`backend/app/main.py`):**
  - Add per-run upload fixture staging (`POST /api/runs/{run_id}/fixtures`, `GET`, `DELETE`) stored under `storage/fixtures/<run_id>/` with filename sanitization, path-traversal protection, and size limits (e.g., 10 MB per file). Pass available fixture filenames (never host paths) into the browser prompt so the LLM references fixtures by bare filename.
- **Staging Browser Context Options (`backend/app/browser/schemas.py`, `backend/app/browser/agent.py`, `frontend/components/steps/Execute.tsx`):**
  - Optional `ignore_https_errors: bool = False` toggle (for internal staging/UAT self-signed certs; default `OFF`).
  - Upgrade default viewport option (`1280×800` or `1440×900`) and optional `full_page_screenshots: bool = False` toggle for capturing long forms in evidence packs.

**Acceptance Criteria:**
- Unit + Playwright tests cover `type_text` enabling a keystroke-gated button, `upload_file` attaching a staged file while rejecting path traversal (`../`), and `ignore_https_errors` propagating to `browser.new_context()`.

---

### Milestone 2D — Screenshot PII Auto-Masking / Blur (`COMPLETED`)

> Shipped: opt-in `mask_pii_screenshots` (default `OFF`, user decision 2026-12-15). When on, a generic JS pass blurs password inputs, non-empty fields whose label/name/id/placeholder matches PII patterns (EN + ID: NIK/KTP, NPWP, rekening, phone, email, address, DOB...), and the value next to a short PII label; the screenshot is taken and the original `style` attribute is restored exactly. Password blur is part of the same toggle (not always-on); text `[REDACTED]` masking in logs/prompts stays always-on. Execute has a **Mask PII in screenshots** switch. Tests: `backend/tests/test_pii_blur.py`.
**Problem:** Password values are masked in logs (`[REDACTED]`), but enterprise test screenshots can accidentally capture sensitive personal or financial fields (national IDs, tax IDs, bank account numbers, phone numbers, email addresses, home addresses).

**Scope:**
- **DOM Blur Pass (`backend/app/browser/dom_distiller.py`, `backend/app/browser/agent.py`):**
  - Add optional `mask_pii_screenshots: bool = False` on `ExecuteRequest` / `BrowserRunRequest`.
  - Immediately before `page.screenshot()`, inject a generic, domain-agnostic JS pass that temporarily applies `filter: blur(8px)` to non-empty inputs/textareas and read-only label-value pairs matching configurable PII label patterns (ID number, tax ID, account number, phone, email, address, mother's maiden name, date of birth), captures the screenshot, and removes the inline blur right after so page state is untouched.
  - Always mask password inputs regardless of toggle state (never capture plaintext passwords in screenshots).
- **Frontend (`frontend/components/steps/Execute.tsx`):**
  - Add **`Mask PII in screenshots`** switch under Run settings.

**Acceptance Criteria:**
- Playwright test verifies sensitive inputs receive blur styling during capture and are cleanly unblurred afterward, with zero visual regression when disabled.

---

### Milestone 2E — Multi-Engine DB Verifier (SQL Server / MySQL) & API-Only Execution Mode (`COMPLETED`)

> Shipped: `mysql://` (optional `pymysql`, session `READ ONLY` + `max_execution_time`) and `mssql://` / `sqlserver://` (optional `pymssql`, autocommit off + rollback after every query, login/statement timeouts; `pip install .[mysql]` / `.[mssql]`). Guardrail also blocks `OPENROWSET`, `OPENQUERY`, `OPENDATASOURCE`, `LOAD_FILE`, `SHUTDOWN`, `KILL`; `SELECT TOP N` passes. `execution_mode="api_only"` reuses `ApiCheckSpec` (+ `headers`, `query_params`, `json_body`, new `not_exists` operator): each check is sent with `httpx` (no redirects) against the run's host allowlist, `readonly_mode` blocks non-GET/HEAD/OPTIONS, `{{api_token}}` / `{{username}}` / `{{password}}` are filled at runtime and redacted. Runs alongside DB-only cases as `api-verifier-1`; results reuse the API log/check evidence, so Sign-Off and exports need no new fields. Review has an **API only** mode with Headers / Query / JSON body; Execute shows a runtime **API token** field. Spreadsheet import: Execution Mode `API only` (or a row with only an API Check) imports as api_only; optional **API Request** column takes JSON `{"headers", "query_params", "json_body"}`; shorthand gains `<path> not exists`. Not done: pyodbc / `ApplicationIntent=ReadOnly`. Tests: `backend/tests/test_api_only_and_db_engines.py`.
**Problem:** Enterprise stacks frequently run on SQL Server (MSSQL) or MySQL rather than PostgreSQL/SQLite, and many integration/security test cases validate REST endpoints directly (payload validation, idempotency, unauthorized access) without a UI screen.

**Scope:**
- **DB Verifier Extension (`backend/app/db_verify/schemas.py`, `guardrails.py`, `runner.py`):**
  - Expand `DbEngine` to `Literal["sqlite", "postgresql", "mssql", "mysql"]`.
  - Support `mssql://` / `sqlserver://` (via optional `pymssql` or `pyodbc`, enforcing `ApplicationIntent=ReadOnly` / transaction read-only + statement timeout) and `mysql://` (via optional `pymysql`, enforcing `SET SESSION TRANSACTION READ ONLY` + `max_execution_time`).
  - Reuse the existing `validate_readonly_sql` guardrail (supporting MSSQL `SELECT TOP N` syntax cleanly) and clear install guidance if an optional driver is missing.
- **API-Only Execution Mode (`backend/app/api_verify/` + `backend/app/main.py`):**
  - Extend `ExecutionMode` to `Literal["ui", "ui_db", "db_only", "api_only"]`.
  - Define strict `ApiCheckSpec` (`method`, `path`, `headers`, `query_params`, `json_body`, `expected_status`, `json_assertions` such as `equals`, `contains`, `exists`, `not_exists`).
  - Enforce the same per-run host allowlist (`allowed_hosts_for_url`), runtime-only auth header/token substitution (`[REDACTED]` in logs/artifacts), and read-only guard compatibility (`readonly_mode` blocks non-GET API checks with clear warning).
  - Wire into Review editor, Execute live view + evidence panel, and Sign-Off deterministic facts.

**Acceptance Criteria:**
- Guardrails reject any non-`SELECT` SQL across all 4 DB engines and reject off-origin URLs in `api_only` checks.
- API and DB evidence cards render cleanly in `Execute.tsx` and export into Sign-Off reports.

---

### Milestone 2F — Cross-TC Shared Runtime Context for Sequential Flows (`COMPLETED`)

> Shipped: `BrowserDecision.captured_vars` on a `test_passed` finish, sanitized by `sanitize_captured_vars` (snake_case keys ≤40 chars, max 10, values ≤200 chars; drops keys with parts like password/token/secret/key/session/otp/pin/card and any value containing a runtime password). In `sequential` order, cases now run in the user's order across UI and DB/API-only cases (DB-only is no longer hoisted first); captured values flow forward as `upstream_context` ("Upstream Flow Context" prompt line) and into DB check params (`:record_id` / `{{record_id}}`). Evidence shows "Passed to next tests" live. Persisted in `test_executions.captured_vars_json`; a sequential rerun of downstream cases is seeded with values captured earlier by cases not being re-run. Tests: `backend/tests/test_shared_flow_context.py`.
**Problem:** In chained sequential workflows (e.g., *TC-01 Create Application* → *TC-02 Reviewer Approves Application* → *TC-03 Verify DB Record*), downstream tests need the identifier created by an upstream test.

**Scope:**
- **Lightweight Context Bag (`backend/app/browser/schemas.py`, `backend/app/browser/agent.py`, `backend/app/main.py`):**
  - Allow the Browser Agent's final `BrowserDecision` to emit optional `captured_vars: dict[str, str]` (strictly non-secret short identifiers like `record_id`, `order_no`, `created_url`; sanitized against secrets).
  - In `sequential` execution, carry `shared_context` forward to subsequent TCs:
    - Expose read-only `Upstream Flow Context` summary in the next TC's browser prompt.
    - Expose safe `captured_*` keys to `resolve_check_params` in `backend/app/db_verify/runner.py` so post-UI SQL checks can bind `:record_id` / `{{record_id}}`.

**Acceptance Criteria:**
- Sequential flow test confirms TC #1 captures an ID, TC #2 receives it in prompt/DB check params, and no runtime password or secret can ever leak into `shared_context`.

---

## Cross-Cutting Quality & Safety Standards (Every Milestone)

1. **Zero proprietary data in repository:** All fixtures, unit tests, templates, and docs use strictly synthetic/public data.
2. **Zero fake agents / zero benchmark theater:** No site-specific `if/elif` scripts; report only real test runs and real verification results.
3. **Deterministic Sign-Off integrity:** Verdict (`GO` / `CONDITIONAL_GO` / `NO_GO`), counts, RTM, and defects are always computed deterministically from real BugHive execution artifacts.
4. **Verification gate per milestone:**
   - Backend: `.venv\Scripts\python.exe -m ruff check backend` + `.venv\Scripts\python.exe -m pytest backend/tests`
   - Frontend: `cd frontend && npm run lint && npx tsc --noEmit && npm run build`
   - UI: Headless Playwright check in `light` & `dark` themes at `390px`, `1440px`, and `1920px` (0 console errors, 0 horizontal scroll).
5. **Context hygiene:** Update `context/STATE.md` and `context/DECISIONS.md` after each milestone (keep `context/` gitignored).
