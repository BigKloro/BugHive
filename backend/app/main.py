"""FastAPI entrypoint for the local BugHive SIT workflow."""

from __future__ import annotations

import json
import re
import shutil
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing, asynccontextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

import anyio
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator

from app.agents.flow_analyzer import (
    FlowAnalysisResult,
    FlowEstimate,
    analyze_test_flows,
    estimate_flow_analysis,
)
from app.agents.graph import stream_test_generation
from app.agents.nodes import regenerate_single_test_case
from app.agents.schemas import Severity, SpecNote
from app.api_verify import run_api_checks
from app.browser.agent import PlaywrightBrowserAgent, stream_parallel_suite
from app.browser.api_logs import ApiCheckSpec, evaluate_api_checks
from app.browser.guardrails import allowed_hosts_for_url, origin_for_url, sanitize_captured_vars
from app.browser.playbook import SitePlaybook
from app.browser.schemas import BrowserRunRequest, BrowserRunResult, RoleCredential
from app.core.access import LOCAL_ORIGINS, AccessGuardMiddleware
from app.core.cli_llm import create_cli_model
from app.core.config import (
    ModelPairingConfig,
    PresetId,
    Settings,
    get_demo_presets,
    get_provider_catalog,
    get_settings,
    is_provider_available,
)
from app.core.db import SitDatabase
from app.core.jira import JiraError, fetch_issue
from app.core.usage import TokenUsage, add_phase_usage, metering
from app.db_verify import (
    DbCheckSpec,
    DbConnectionTestResult,
    DbGuardrailError,
    ExecutionMode,
    mask_dsn,
    run_db_checks,
    test_db_connection,
    validate_readonly_sql,
)
from app.rag.corpus_gen import generate_demo_corpus
from app.rag.ingest import ingest_corpus, ingest_custom_spec
from app.rag.pdf_import import PdfExtractResult, PdfImportError, extract_prd_pdf
from app.rag.retriever import HybridRetriever
from app.rag.schemas import (
    CustomSpecUploadRequest,
    RequirementSpec,
    SearchRequest,
    SearchResponse,
)
from app.signoff.documents import (
    render_evidence_docx,
    render_evidence_pdf,
    render_signoff_docx,
    render_signoff_pdf,
)
from app.signoff.export_sheet import export_csv, export_xlsx
from app.signoff.generator import (
    _fallback_narrative,
    compute_signoff_facts,
    generate_signoff_report,
    render_markdown,
)
from app.signoff.google_sheets import (
    GoogleSheetsError,
    build_oauth_url,
    complete_oauth_callback,
    disconnect_google,
    download_drive_spreadsheet,
    google_status,
    list_drive_spreadsheets,
    parse_google_drive_ref,
    upload_xlsx_as_google_sheet,
)
from app.signoff.import_sheet import (
    ImportPreviewResult,
    SheetImportError,
    build_import_template_xlsx,
    parse_spreadsheet,
)

_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_BUSY_STATUSES = {"generating", "executing"}
# ponytail: in-process lock (backend runs as one uvicorn process); move to a DB status if it scales out.
_FLOW_ANALYSIS_RUNS: set[str] = set()
_GOOGLE_OAUTH_STATES: dict[str, float] = {}
_OAUTH_STATE_TTL_SECONDS = 900.0
_DRIVE_PREVIEW_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_DRIVE_CACHE_TTL_SECONDS = 300.0
_DRIVE_CACHE_MAX_ENTRIES = 16

BrowserAgentBuilder = Callable[[Path], PlaywrightBrowserAgent]


# ---------------------------------------------------------------- DI hooks


def get_db(request: Request) -> SitDatabase:
    return request.app.state.db


@lru_cache(maxsize=1)
def get_retriever() -> HybridRetriever:
    """Process-wide singleton: embedded Qdrant allows one client per storage path."""
    return HybridRetriever()


def get_llm_factory() -> Callable[..., BaseChatModel]:
    return create_cli_model


def get_artifacts_dir() -> Path:
    return get_settings().artifacts_dir


def get_agent_builder(
    llm_factory: Annotated[Callable[..., BaseChatModel], Depends(get_llm_factory)],
) -> BrowserAgentBuilder:
    def _build(artifacts_dir: Path) -> PlaywrightBrowserAgent:
        return PlaywrightBrowserAgent(llm_factory=llm_factory, artifacts_dir=artifacts_dir)

    return _build


DbDep = Annotated[SitDatabase, Depends(get_db)]
RetrieverDep = Annotated[HybridRetriever, Depends(get_retriever)]
LlmFactoryDep = Annotated[Callable[..., BaseChatModel], Depends(get_llm_factory)]
ArtifactsDirDep = Annotated[Path, Depends(get_artifacts_dir)]
AgentBuilderDep = Annotated[BrowserAgentBuilder, Depends(get_agent_builder)]


# ---------------------------------------------------------------- app


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    db = SitDatabase()
    await db.init()
    for run in await db.list_runs():  # a crash mid-stream must not leave a run busy forever
        if run["status"] in _BUSY_STATUSES:
            await db.update_run_fields(
                run["id"], status="planned" if run["test_case_count"] else "draft"
            )
    app.state.db = db
    yield


app = FastAPI(title="BugHive", version="0.2.0", lifespan=lifespan)
# Added before CORS so CORS stays outermost: preflights pass and 401/403 carry CORS headers.
app.add_middleware(AccessGuardMiddleware, settings=get_settings())
app.add_middleware(
    CORSMiddleware,
    allow_origins=[*LOCAL_ORIGINS, *get_settings().extra_origins],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "WWW-Authenticate"],
)


# ---------------------------------------------------------------- request bodies


def _check_http_url(value: str) -> str:
    parsed = urlparse(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("target_url must be an absolute http(s) URL")
    return value.strip()


class RunCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    preset: PresetId = "custom"
    target_url: str | None = None
    extra_allowed_hosts: list[str] = Field(default_factory=list)
    pasted_spec: str = ""
    use_rag: bool = False
    feature_query: str = ""
    persona: str = "standard_user"
    model_pairing: ModelPairingConfig | None = None
    spec_notes: list[SpecNote] = Field(default_factory=list)

    @field_validator("target_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return _check_http_url(v) if v else None


class RunUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    preset: PresetId | None = None
    target_url: str | None = None
    extra_allowed_hosts: list[str] | None = None
    pasted_spec: str | None = None
    use_rag: bool | None = None
    feature_query: str | None = None
    persona: str | None = None
    model_pairing: ModelPairingConfig | None = None
    spec_notes: list[SpecNote] | None = None

    @field_validator("target_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return _check_http_url(v) if v else None


class TestCaseIn(BaseModel):
    id: str | None = None
    test_id: str | None = None
    dimension: str = "manual"
    category: str = ""
    title: str = Field(..., min_length=1, max_length=300)
    severity: Severity = "high"
    persona: str = "standard_user"
    preconditions: str = ""
    navigation_goal: str = ""
    expected_observable_assertion: str = ""
    source_req_ids: list[str] = Field(default_factory=list)
    approved: bool = True
    review_note: str = ""
    execution_mode: ExecutionMode = "ui"
    db_checks: list[DbCheckSpec] = Field(default_factory=list)
    api_checks: list[ApiCheckSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_mode_and_db_checks(self) -> TestCaseIn:
        if self.execution_mode in {"ui", "ui_db"}:
            if len(self.navigation_goal.strip()) < 5:
                raise ValueError(
                    "navigation_goal must be at least 5 characters when execution_mode is "
                    f"'{self.execution_mode}'."
                )
            if len(self.expected_observable_assertion.strip()) < 5:
                raise ValueError(
                    "expected_observable_assertion must be at least 5 characters when "
                    f"execution_mode is '{self.execution_mode}'."
                )
        if self.execution_mode in {"ui_db", "db_only"} and len(self.db_checks) < 1:
            raise ValueError(
                f"At least 1 DB check is required when execution_mode is '{self.execution_mode}'."
            )
        for chk in self.db_checks:
            if not chk.id.strip():
                chk.id = f"dbc_{uuid.uuid4().hex[:8]}"
            try:
                chk.query = validate_readonly_sql(chk.query)
            except DbGuardrailError as exc:
                raise ValueError(f"Unsafe SQL in DB check '{chk.label}': {exc}") from exc
        if self.execution_mode == "api_only":
            if not self.api_checks:
                raise ValueError("At least 1 API check is required when execution_mode is 'api_only'.")
            for api_chk in self.api_checks:
                if api_chk.method == "ANY" or "*" in api_chk.path_pattern:
                    raise ValueError(
                        f"API check '{api_chk.label}' needs a concrete method and path for api_only."
                    )
        for api_chk in self.api_checks:
            if not api_chk.id.strip():
                api_chk.id = f"apic_{uuid.uuid4().hex[:8]}"
            if api_chk.json_path is not None:
                cleaned_jp = api_chk.json_path.strip()
                api_chk.json_path = cleaned_jp or None
            if (
                api_chk.json_path
                and api_chk.operator in {"equals", "contains"}
                and (api_chk.expected_value is None or not api_chk.expected_value.strip())
            ):
                raise ValueError(
                    f"API check '{api_chk.label}' requires expected_value when json_path is set "
                    f"with operator '{api_chk.operator}'."
                )
        return self


class TestCasesReplace(BaseModel):
    test_cases: list[TestCaseIn]


class DbConnectionTestRequest(BaseModel):
    db_profile: str | None = None
    db_dsn: SecretStr | None = None


class RoleCredentialIn(BaseModel):
    role: str = Field(..., min_length=1, max_length=60)
    username: str = Field(..., min_length=1, max_length=200)
    password: SecretStr = SecretStr("")


class ExecuteRequest(BaseModel):
    test_case_ids: list[str] | None = None
    concurrency: int = Field(default=2, ge=1, le=3)
    execution_order: Literal["parallel", "sequential"] = "parallel"
    stop_on_failure: bool = False
    headless: bool = True
    readonly_mode: bool = False
    max_steps: int = Field(default=15, ge=1, le=40)  # default 15; hard ceiling 40 for long forms
    ignore_https_errors: bool = False  # opt-in for self-signed staging/UAT certs
    full_page_screenshots: bool = False
    mask_pii_screenshots: bool = False
    mask_username: bool = False  # mask the login username in api_only evidence; off: usernames show
    # Transient credentials & DB target: used for this request only, never persisted or echoed.
    login_username: str | None = None
    login_password: SecretStr | None = None
    role_credentials: list[RoleCredentialIn] = Field(default_factory=list, max_length=10)
    db_profile: str | None = None
    db_dsn: SecretStr | None = None
    api_token: SecretStr | None = None  # fills {{api_token}} in api_only checks; runtime-only


class IngestRequest(BaseModel):
    recreate: bool = False


class RegenerateCaseRequest(BaseModel):
    instruction: str = Field(default="", max_length=500)


class ExportMetaBody(BaseModel):
    project_name: str = Field(default="", max_length=200)
    project_no: str = Field(default="", max_length=100)
    created_by: str = Field(default="", max_length=150)


class SheetExportRequest(ExportMetaBody):
    format: Literal["xlsx", "csv"] = "xlsx"


class SignoffExportRequest(ExportMetaBody):
    format: Literal["pdf", "docx", "md"] = "pdf"


class EvidenceExportRequest(ExportMetaBody):
    format: Literal["docx", "pdf"] = "docx"
    screenshot_mode: Literal["all", "key"] = "all"


class DriveImportPreviewRequest(BaseModel):
    url_or_id: str = Field(..., min_length=4, max_length=2000)
    sheet_name: str | None = None
    column_mapping: dict[str, str | None] | None = None


class ImportCommitRequest(BaseModel):
    mode: Literal["replace", "append"] = "replace"
    test_cases: list[TestCaseIn] = Field(..., min_length=1)
    requirements: list[RequirementSpec] = Field(default_factory=list)
    source_note: SpecNote | None = None


# ---------------------------------------------------------------- helpers


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


async def _require_run(db: SitDatabase, run_id: str) -> dict[str, Any]:
    run = await db.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


def effective_concurrency(provider: str, requested: int) -> int:
    # agy: one browser runner at a time keeps headless call volume low (Antigravity account safety).
    return 1 if provider == "agy" else requested


def _require_idle(run: dict[str, Any]) -> None:
    if run["status"] in _BUSY_STATUSES:
        raise HTTPException(status_code=409, detail=f"Run is busy ({run['status']}).")


async def _save_phase_usage(db: SitDatabase, run: dict[str, Any], phase: str, meter: TokenUsage) -> None:
    """Add a phase's LLM spend to the run (the run is idle-locked, so the loaded totals are current)."""
    if meter.calls:
        totals = add_phase_usage(run.get("token_usage"), phase, meter)
        await db.update_run_fields(run["id"], token_usage=totals)


def _persistable(event: dict[str, Any]) -> bool:
    return event["event"] in {"swarm.agent_status", "swarm.message"}


class _ClosingStreamingResponse(StreamingResponse):
    """Close the SSE generator as soon as the response ends, so its finally runs on disconnect."""

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()  # type: ignore[attr-defined]


def _sse_response(stream: AsyncIterator[str]) -> StreamingResponse:
    return _ClosingStreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _store_unavailable(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=503, detail=f"Local knowledge base unavailable: {type(exc).__name__}: {exc}"
    )


def _safe_slug(text: str, fallback: str = "sit-run") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug[:48].strip("-") or fallback


def _prune_oauth_states() -> None:
    now = time.monotonic()
    expired = [k for k, ts in _GOOGLE_OAUTH_STATES.items() if now - ts > _OAUTH_STATE_TTL_SECONDS]
    for k in expired:
        _GOOGLE_OAUTH_STATES.pop(k, None)


def _prune_drive_cache() -> None:
    now = time.monotonic()
    expired = [
        k for k, (ts, _) in _DRIVE_PREVIEW_CACHE.items() if now - ts > _DRIVE_CACHE_TTL_SECONDS
    ]
    for k in expired:
        _DRIVE_PREVIEW_CACHE.pop(k, None)


def _get_cached_drive_download(key: tuple[str, str]) -> dict[str, Any] | None:
    _prune_drive_cache()
    entry = _DRIVE_PREVIEW_CACHE.get(key)
    return entry[1] if entry is not None else None


def _put_cached_drive_download(key: tuple[str, str], payload: dict[str, Any]) -> None:
    _prune_drive_cache()
    if key not in _DRIVE_PREVIEW_CACHE and len(_DRIVE_PREVIEW_CACHE) >= _DRIVE_CACHE_MAX_ENTRIES:
        oldest = min(_DRIVE_PREVIEW_CACHE, key=lambda k: _DRIVE_PREVIEW_CACHE[k][0])
        _DRIVE_PREVIEW_CACHE.pop(oldest, None)
    _DRIVE_PREVIEW_CACHE[key] = (time.monotonic(), payload)


def _parse_column_mapping_json(raw: str | None) -> dict[str, str | None] | None:
    if raw is None or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid column_mapping JSON.") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="column_mapping must be a JSON object.")
    return {str(k): (str(v) if v is not None else None) for k, v in parsed.items()}


async def _read_upload_bounded(file: UploadFile, max_bytes: int = 15 * 1024 * 1024) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        chunks.append(chunk)
        if total > max_bytes:
            break
    return b"".join(chunks)


def _dedup_requirements(reqs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for req in reqs:
        req_id = str(req.get("req_id") or "").strip()
        if not req_id or req_id in seen:
            continue
        seen.add(req_id)
        out.append(req)
    return out


def _upsert_spec_note(
    existing: list[dict[str, Any]],
    note: SpecNote | None,
) -> list[dict[str, Any]]:
    notes = list(existing)
    if note is None:
        return notes
    note_dict = note.model_dump(mode="json")
    for idx, item in enumerate(notes):
        if (
            isinstance(item, dict)
            and item.get("kind") == note_dict["kind"]
            and item.get("label") == note_dict["label"]
        ):
            notes[idx] = note_dict
            return notes
    notes.append(note_dict)
    return notes


def _resolve_db_dsn(
    db_dsn: SecretStr | None,
    db_profile: str | None,
    cfg: Settings,
) -> tuple[str | None, str | None]:
    """Resolve a transient DSN or named DB profile without ever echoing raw credentials."""
    raw_dsn = db_dsn.get_secret_value().strip() if db_dsn is not None else ""
    if raw_dsn:
        return raw_dsn, None
    profile = (db_profile or "").strip()
    if profile:
        profiles = cfg.get_db_profiles_map()
        resolved = profiles.get(profile.lower())
        if resolved:
            return resolved, None
        return None, f"Unknown database profile '{profile}'."
    return None, None


def _append_evidence(base: str, extra: str) -> str:
    base_clean = (base or "").strip()
    extra_clean = (extra or "").strip()
    if base_clean and extra_clean:
        return f"{base_clean} | {extra_clean}"
    return base_clean or extra_clean


async def _evaluate_post_checks(
    tc: dict[str, Any],
    *,
    base_evidence: str,
    run: dict[str, Any],
    body: ExecuteRequest,
    password: str | None,
    resolved_dsn: str | None,
    dsn_error: str | None,
    cfg: Settings,
    flow_context: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run deterministic read-only DB checks and map results to execution fields."""
    raw_checks = list(tc.get("db_checks") or [])
    checks: list[DbCheckSpec] = []
    for raw_chk in raw_checks:
        try:
            checks.append(DbCheckSpec.model_validate(raw_chk))
        except Exception as exc:  # noqa: BLE001
            msg = f"Invalid DB check specification: {exc}"
            return {
                "outcome": "agent_blocked",
                "failure_reason": "db_query_blocked",
                "blocker_action_needed": msg,
                "evidence_summary": _append_evidence(base_evidence, msg),
                "db_check_results": [],
            }

    if not checks:
        msg = "No read-only DB checks configured for this test case."
        return {
            "outcome": "agent_blocked",
            "failure_reason": "db_query_blocked",
            "blocker_action_needed": msg,
            "evidence_summary": _append_evidence(base_evidence, msg),
            "db_check_results": [],
        }

    if not resolved_dsn:
        action_needed = (
            dsn_error
            or "Select a configured DB profile or provide a read-only database DSN "
            "in Execute settings."
        )
        detail = dsn_error or "No read-only database target configured for DB verification."
        return {
            "outcome": "agent_blocked",
            "failure_reason": "db_connection_error",
            "blocker_action_needed": action_needed,
            "evidence_summary": _append_evidence(base_evidence, detail),
            "db_check_results": [],
        }

    ctx = {
        "login_username": body.login_username or "",
        "persona": str(tc.get("persona") or ""),
        "test_id": str(tc.get("test_id") or ""),
        "run_id": str(run["id"]),
    }
    # Sanitized captured_vars from this/earlier tests in a sequential flow (bind :record_id etc.).
    ctx = {**(flow_context or {}), **ctx}
    secrets: tuple[str, ...] = (password,) if password else ()
    results, status_code = await anyio.to_thread.run_sync(
        lambda: run_db_checks(
            checks,
            dsn=resolved_dsn,
            context=ctx,
            secrets=secrets,
            project_root=cfg.project_root,
        )
    )
    serialized = [r.model_dump(mode="json") for r in results]

    if status_code == "connection_error":
        err = (results[0].error if results and results[0].error else None) or (
            "Check DB connection."
        )
        return {
            "outcome": "agent_blocked",
            "failure_reason": "db_connection_error",
            "blocker_action_needed": err,
            "evidence_summary": _append_evidence(base_evidence, f"DB connection error: {err}"),
            "db_check_results": serialized,
        }

    if status_code == "query_blocked":
        err = next((r.error for r in results if r.error), None) or (
            "Database query blocked by read-only SQL guardrails."
        )
        return {
            "outcome": "agent_blocked",
            "failure_reason": "db_query_blocked",
            "blocker_action_needed": err,
            "evidence_summary": _append_evidence(base_evidence, f"DB query blocked: {err}"),
            "db_check_results": serialized,
        }

    failed_notes: list[str] = []
    for r in results:
        if not r.passed:
            if r.error:
                failed_notes.append(f"DB check failed: {r.label} — {r.error}")
            else:
                failed_notes.append(
                    f"DB check failed: {r.label} — expected {r.expected_summary}, "
                    f"actual {r.actual_summary}"
                )
    if failed_notes:
        return {
            "outcome": "bug_detected",
            "failure_reason": None,
            "blocker_action_needed": None,
            "evidence_summary": _append_evidence(base_evidence, "; ".join(failed_notes)),
            "db_check_results": serialized,
        }

    return {
        "outcome": "test_passed",
        "failure_reason": None,
        "blocker_action_needed": None,
        "evidence_summary": _append_evidence(
            base_evidence, f"DB checks passed ({len(results)}/{len(results)})."
        ),
        "db_check_results": serialized,
    }


async def _evaluate_api_only(
    tc: dict[str, Any], *, run: dict[str, Any], body: ExecuteRequest, password: str | None
) -> dict[str, Any]:
    """Send a case's API checks as real requests (no browser) and map them to execution fields."""
    try:
        checks = [ApiCheckSpec.model_validate(c) for c in (tc.get("api_checks") or [])]
    except Exception as exc:  # noqa: BLE001
        checks, invalid = [], f"Invalid API check specification: {exc}"
    else:
        invalid = "" if checks else "No API checks configured for this test case."
    if invalid:
        return {"outcome": "agent_blocked", "failure_reason": "api_request_error",
                "blocker_action_needed": invalid, "evidence_summary": invalid,
                "api_logs": [], "api_check_results": []}
    logs, results, blocker = await run_api_checks(
        checks,
        base_url=run["target_url"],
        allowed_hosts=allowed_hosts_for_url(run["target_url"], run["extra_allowed_hosts"]),
        readonly=body.readonly_mode,
        verify_tls=not body.ignore_https_errors,
        mask_username=body.mask_username,
        placeholders={
            "api_token": body.api_token.get_secret_value() if body.api_token else "",
            "username": body.login_username or "",
            "password": password or "",
        },
    )
    out = {"api_logs": [lg.model_dump(mode="json") for lg in logs],
           "api_check_results": [r.model_dump(mode="json") for r in results]}
    failed = [r for r in results if not r.passed]
    notes = "; ".join(f"API check failed: {r.label} — {r.actual_summary}" for r in failed)
    if blocker:
        first_err = next(r.error for r in results if r.error)
        return {**out, "outcome": "agent_blocked", "failure_reason": blocker,
                "blocker_action_needed": first_err, "evidence_summary": notes}
    if failed:
        return {**out, "outcome": "bug_detected", "failure_reason": None,
                "blocker_action_needed": None, "evidence_summary": notes}
    return {**out, "outcome": "test_passed", "failure_reason": None, "blocker_action_needed": None,
            "evidence_summary": f"API checks passed ({len(results)}/{len(results)})."}


# ---------------------------------------------------------------- health & providers


@app.get("/health")
def health(request: Request) -> dict[str, Any]:
    # Resolved inside try (honouring test overrides): a locked/missing store reports null, not 500.
    make_retriever = request.app.dependency_overrides.get(get_retriever, get_retriever)
    try:
        points: int | None = make_retriever().collection_points_count()
    except Exception:  # noqa: BLE001
        points = None
    cfg = get_settings()
    return {
        "status": "ok",
        "providers": {
            "claude_code": is_provider_available("claude_code"),
            "agy": is_provider_available("agy"),
        },
        "qdrant_points": points,
        "default_pairing": cfg.default_model_pairing().model_dump(mode="json"),
        "jira": cfg.jira_enabled,
        "google_sheets": google_status(cfg),
        "db_profiles": cfg.list_db_profiles_public(),
    }


@app.get("/api/db/profiles")
def get_db_profiles() -> dict[str, list[dict[str, str]]]:
    return {"profiles": get_settings().list_db_profiles_public()}


@app.post("/api/db/test-connection", response_model=DbConnectionTestResult)
async def post_db_test_connection(body: DbConnectionTestRequest) -> DbConnectionTestResult:
    cfg = get_settings()
    dsn, dsn_error = _resolve_db_dsn(body.db_dsn, body.db_profile, cfg)
    if dsn_error:
        raise HTTPException(status_code=400, detail=dsn_error)
    if not dsn:
        raise HTTPException(
            status_code=400,
            detail="Provide either a configured db_profile or a read-only db_dsn.",
        )
    return await anyio.to_thread.run_sync(
        lambda: test_db_connection(dsn, project_root=cfg.project_root)
    )


@app.get("/api/providers")
def providers() -> dict[str, object]:
    return get_provider_catalog()


@app.get("/api/presets")
def presets() -> dict[str, dict[str, object]]:
    return get_demo_presets()


# ---------------------------------------------------------------- integrations (Jira, PDF, Google)


@app.get("/api/google/status")
def get_google_status() -> dict[str, Any]:
    return google_status()


@app.get("/api/google/auth-url")
def get_google_auth_url() -> dict[str, str]:
    _prune_oauth_states()
    try:
        url, state = build_oauth_url()
    except GoogleSheetsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    _GOOGLE_OAUTH_STATES[state] = time.monotonic()
    return {"url": url}


@app.get("/api/google/callback")
def google_oauth_callback(
    code: str = "",
    state: str = "",
    error: str | None = None,
) -> RedirectResponse:
    _prune_oauth_states()
    if error:
        raise HTTPException(status_code=400, detail=f"Google OAuth declined: {error}")
    issued_at = _GOOGLE_OAUTH_STATES.pop(state, None)
    if issued_at is None or (time.monotonic() - issued_at) > _OAUTH_STATE_TTL_SECONDS:
        raise HTTPException(status_code=400, detail="Invalid or expired Google OAuth state.")
    try:
        complete_oauth_callback(code=code, state=state, expected_state=state)
    except GoogleSheetsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    _DRIVE_PREVIEW_CACHE.clear()
    return RedirectResponse("http://localhost:3000/#/settings?google=connected", status_code=302)


@app.post("/api/google/disconnect")
def post_google_disconnect() -> dict[str, bool]:
    disconnect_google()
    _DRIVE_PREVIEW_CACHE.clear()
    return {"disconnected": True}


@app.get("/api/google/drive/files")
async def get_google_drive_files(
    q: str = "",
    limit: int = 25,
) -> dict[str, list[dict[str, Any]]]:
    try:
        files = await anyio.to_thread.run_sync(
            lambda: list_drive_spreadsheets(query=q, limit=limit)
        )
    except GoogleSheetsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return {"files": files}


@app.get("/api/site-memory")
async def get_site_memory(db: DbDep, origin: str | None = None) -> dict[str, Any]:
    rows = await db.list_site_memory(origin=origin)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["origin"], []).append(
            {
                "note": row["note"],
                "hits": row["hits"],
                "updated_at": row["updated_at"],
            }
        )
    return {
        "origins": [
            {"origin": orig, "notes": notes}
            for orig, notes in grouped.items()
        ]
    }


@app.delete("/api/site-memory")
async def delete_site_memory(db: DbDep, origin: str | None = None) -> dict[str, int]:
    deleted = await db.clear_site_memory(origin=origin)
    return {"deleted": deleted}


@app.get("/api/jira/issue")
def get_jira_issue(key: str) -> dict[str, Any]:
    try:
        return fetch_issue(key)
    except JiraError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@app.post("/api/specs/import-pdf", response_model=PdfExtractResult)
async def import_prd_pdf(file: Annotated[UploadFile, File()]) -> PdfExtractResult:
    # Stops just past the extractor's 20 MB limit, which then rejects the file.
    raw = await _read_upload_bounded(file, max_bytes=20 * 1024 * 1024)
    try:
        return await anyio.to_thread.run_sync(
            lambda: extract_prd_pdf(raw, filename=file.filename or "prd.pdf")
        )
    except PdfImportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


# ---------------------------------------------------------------- local RAG


@app.post("/api/rag/ingest-demo")
def rag_ingest_demo(retriever: RetrieverDep, body: IngestRequest | None = None) -> dict[str, Any]:
    settings = get_settings()
    generated = False
    if not any(settings.corpus_dir.glob("*.md")):
        generate_demo_corpus()
        generated = True
    try:
        result = ingest_corpus(
            recreate=bool(body and body.recreate),
            client=retriever.client,
            models_holder=retriever.models,
        )
    except Exception as exc:
        raise _store_unavailable(exc) from exc
    return {**result, "corpus_generated": generated}


@app.post("/api/rag/specs")
def rag_upload_spec(body: CustomSpecUploadRequest, retriever: RetrieverDep) -> dict[str, Any]:
    try:
        return ingest_custom_spec(
            doc_id=body.doc_id,
            title=body.title,
            content=body.content,
            feature_area=body.feature_area,
            version=body.version,
            client=retriever.client,
            models_holder=retriever.models,
        )
    except Exception as exc:
        raise _store_unavailable(exc) from exc


@app.post("/api/rag/search")
def rag_search(body: SearchRequest, retriever: RetrieverDep) -> SearchResponse:
    try:
        return retriever.search(
            body.query,
            mode=body.mode,
            top_k=body.top_k,
            candidate_k=body.candidate_k,
            status_filter=body.status_filter,
        )
    except Exception as exc:
        raise _store_unavailable(exc) from exc


# ---------------------------------------------------------------- SIT runs CRUD


@app.get("/api/runs")
async def list_runs(db: DbDep) -> list[dict[str, Any]]:
    return await db.list_runs()


def _merge_hosts(*groups: list[str]) -> list[str]:
    merged: list[str] = []
    for grp in groups:
        for host in grp:
            h = host.strip()
            if h and h not in merged:
                merged.append(h)
    return merged


@app.post("/api/runs", status_code=201)
async def create_run(body: RunCreate, db: DbDep) -> dict[str, Any]:
    settings = get_settings()
    demo_presets = get_demo_presets(settings)
    extra_hosts = list(body.extra_allowed_hosts)
    if body.preset in demo_presets:
        preset_cfg = demo_presets[body.preset]
        target_url = str(preset_cfg["url"])
        preset_hosts = [str(h) for h in preset_cfg["extra_allowed_hosts"]]  # type: ignore[attr-defined]
        extra_hosts = _merge_hosts(preset_hosts, extra_hosts)
    elif body.target_url:
        target_url = body.target_url
    else:
        raise HTTPException(status_code=422, detail="target_url is required for custom runs.")
    pairing = body.model_pairing or settings.default_model_pairing()
    payload = body.model_dump(exclude={"target_url", "model_pairing", "extra_allowed_hosts"})
    return await db.create_run(
        {
            **payload,
            "target_url": target_url,
            "extra_allowed_hosts": extra_hosts,
            "model_pairing": pairing.model_dump(mode="json"),
        }
    )


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str, db: DbDep) -> dict[str, Any]:
    return await _require_run(db, run_id)


@app.patch("/api/runs/{run_id}")
async def update_run(run_id: str, body: RunUpdate, db: DbDep) -> dict[str, Any]:
    run = await _require_run(db, run_id)
    _require_idle(run)
    fields = body.model_dump(exclude_unset=True, exclude_none=True, mode="json")
    demo_presets = get_demo_presets(get_settings())
    preset = fields.get("preset")
    if preset in demo_presets:
        preset_cfg = demo_presets[preset]
        fields["target_url"] = str(preset_cfg["url"])
        preset_hosts = [str(h) for h in preset_cfg["extra_allowed_hosts"]]  # type: ignore[attr-defined]
        base_hosts = fields.get("extra_allowed_hosts")
        if base_hosts is None:
            base_hosts = run["extra_allowed_hosts"]
        fields["extra_allowed_hosts"] = _merge_hosts(preset_hosts, list(base_hosts))
    await db.update_run_fields(run_id, **fields)
    return await _require_run(db, run_id)


@app.delete("/api/runs/{run_id}")
async def delete_run(run_id: str, db: DbDep, artifacts_dir: ArtifactsDirDep) -> dict[str, bool]:
    if not await db.delete_run(run_id):
        raise HTTPException(status_code=404, detail="Run not found")
    for key in [k for k in _DRIVE_PREVIEW_CACHE if k[0] == run_id]:
        _DRIVE_PREVIEW_CACHE.pop(key, None)
    if _SAFE_RUN_ID_RE.match(run_id):
        shutil.rmtree(artifacts_dir / run_id, ignore_errors=True)
    return {"deleted": True}


# ---------------------------------------------------------------- upload fixtures

_FIXTURE_MAX_BYTES = 10 * 1024 * 1024
_FIXTURE_MAX_FILES = 20
_FIXTURE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class FixtureInfo(BaseModel):
    name: str
    size: int


def sanitize_fixture_name(raw: str) -> str:
    """Bare, filesystem-safe filename: drops any directory part, leading dots and odd characters."""
    base = re.split(r"[\\/]", raw or "")[-1]
    return _FIXTURE_NAME_RE.sub("_", base).strip("._ ")[:120]


def _fixtures_dir(artifacts_dir: Path, run_id: str) -> Path:
    if not _SAFE_RUN_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run id.")
    return artifacts_dir / run_id / "fixtures"


def _list_fixtures(folder: Path) -> list[FixtureInfo]:
    if not folder.is_dir():
        return []
    return [FixtureInfo(name=p.name, size=p.stat().st_size) for p in sorted(folder.iterdir()) if p.is_file()]


@app.get("/api/runs/{run_id}/fixtures", response_model=list[FixtureInfo])
async def list_fixtures(run_id: str, db: DbDep, artifacts_dir: ArtifactsDirDep) -> list[FixtureInfo]:
    await _require_run(db, run_id)
    return _list_fixtures(_fixtures_dir(artifacts_dir, run_id))


@app.post("/api/runs/{run_id}/fixtures", response_model=list[FixtureInfo])
async def upload_fixture(
    run_id: str,
    db: DbDep,
    artifacts_dir: ArtifactsDirDep,
    file: Annotated[UploadFile, File()],
) -> list[FixtureInfo]:
    await _require_run(db, run_id)
    folder = _fixtures_dir(artifacts_dir, run_id)
    name = sanitize_fixture_name(file.filename or "")
    if not name:
        raise HTTPException(status_code=400, detail="Invalid file name.")
    existing = _list_fixtures(folder)
    if len(existing) >= _FIXTURE_MAX_FILES and name not in {f.name for f in existing}:
        raise HTTPException(status_code=400, detail=f"At most {_FIXTURE_MAX_FILES} fixtures per run.")
    data = await _read_upload_bounded(file, max_bytes=_FIXTURE_MAX_BYTES)
    if len(data) > _FIXTURE_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Fixture exceeds 10 MB.")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return _list_fixtures(folder)


@app.delete("/api/runs/{run_id}/fixtures/{name}", response_model=list[FixtureInfo])
async def delete_fixture(run_id: str, name: str, db: DbDep, artifacts_dir: ArtifactsDirDep) -> list[FixtureInfo]:
    await _require_run(db, run_id)
    folder = _fixtures_dir(artifacts_dir, run_id)
    target = (folder / name).resolve()
    if name != sanitize_fixture_name(name) or target.parent != folder.resolve() or not target.is_file():
        raise HTTPException(status_code=404, detail="Fixture not found.")
    target.unlink()
    return _list_fixtures(folder)


@app.put("/api/runs/{run_id}/test-cases")
async def replace_test_cases(run_id: str, body: TestCasesReplace, db: DbDep) -> dict[str, Any]:
    run = await _require_run(db, run_id)
    _require_idle(run)
    own_ids = {tc["id"] for tc in run["test_cases"]}
    given_ids = [tc.id for tc in body.test_cases if tc.id]
    if len(given_ids) != len(set(given_ids)) or not set(given_ids) <= own_ids:
        raise HTTPException(
            status_code=422,
            detail="Test case ids must be unique and belong to this run (omit id for new cases).",
        )
    cases: list[dict[str, Any]] = []
    used_ids = {tc.test_id for tc in body.test_cases if tc.test_id}
    seq = 1
    for tc in body.test_cases:
        case = tc.model_dump(mode="json")
        if not case["test_id"]:
            while f"TC-MAN-{seq:02d}" in used_ids:
                seq += 1
            case["test_id"] = f"TC-MAN-{seq:02d}"
            used_ids.add(case["test_id"])
        cases.append(case)

    kept_ids = {c["id"] for c in cases if c["id"]}
    stale = [e["test_case_id"] for e in run["executions"] if e["test_case_id"] not in kept_ids]
    if stale:
        await db.clear_executions(run_id, stale)
    await db.replace_test_cases(run_id, cases)
    return await _require_run(db, run_id)


@app.post("/api/runs/{run_id}/test-cases/{case_id}/regenerate")
async def regenerate_test_case(
    run_id: str,
    case_id: str,
    body: RegenerateCaseRequest,
    db: DbDep,
    llm_factory: LlmFactoryDep,
) -> dict[str, Any]:
    run = await _require_run(db, run_id)
    _require_idle(run)
    target_case = next((tc for tc in run["test_cases"] if tc["id"] == case_id), None)
    if target_case is None:
        raise HTTPException(status_code=404, detail="Test case not found.")

    meter = TokenUsage()
    try:
        with metering(meter):
            updated_case = await regenerate_single_test_case(
                run=run,
                target_case=target_case,
                instruction=body.instruction,
                llm_factory=llm_factory,
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        await _save_phase_usage(db, run, "generate", meter)

    await db.update_single_test_case(run_id, case_id, updated_case)
    await db.clear_executions(run_id, [case_id])
    extra_fields: dict[str, Any] = {"signoff": None}
    if run["status"] == "signed_off":
        remaining = [e for e in run["executions"] if e["test_case_id"] != case_id]
        extra_fields["status"] = "completed" if remaining else "planned"
    await db.update_run_fields(run_id, **extra_fields)
    return await _require_run(db, run_id)


# ---------------------------------------------------------------- import test cases


@app.get("/api/test-cases/import-template")
def download_import_template() -> Response:
    content = build_import_template_xlsx()
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="bughive-test-cases-template.xlsx"'
        },
    )


@app.post(
    "/api/runs/{run_id}/test-cases/import/preview-file",
    response_model=ImportPreviewResult,
)
async def preview_import_file(
    run_id: str,
    db: DbDep,
    file: Annotated[UploadFile, File()],
    sheet_name: Annotated[str | None, Form()] = None,
    column_mapping: Annotated[str | None, Form()] = None,
) -> ImportPreviewResult:
    run = await _require_run(db, run_id)
    parsed_mapping = _parse_column_mapping_json(column_mapping)
    raw = await _read_upload_bounded(file)
    filename = file.filename or "test-cases.xlsx"
    selected_sheet = (sheet_name or "").strip() or None
    try:
        return await anyio.to_thread.run_sync(
            lambda: parse_spreadsheet(
                raw,
                filename=filename,
                default_persona=run["persona"],
                sheet_name=selected_sheet,
                column_mapping=parsed_mapping,
            )
        )
    except SheetImportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@app.post(
    "/api/runs/{run_id}/test-cases/import/preview-google-drive",
    response_model=ImportPreviewResult,
)
async def preview_import_google_drive(
    run_id: str,
    body: DriveImportPreviewRequest,
    db: DbDep,
) -> ImportPreviewResult:
    run = await _require_run(db, run_id)
    try:
        file_id, _kind, _gid = parse_google_drive_ref(body.url_or_id)
    except GoogleSheetsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    cache_key = (run_id, file_id)
    dl = _get_cached_drive_download(cache_key)
    if dl is None:
        try:
            dl = await anyio.to_thread.run_sync(
                lambda: download_drive_spreadsheet(body.url_or_id)
            )
        except GoogleSheetsError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        _put_cached_drive_download(cache_key, dl)

    selected_sheet = (body.sheet_name or "").strip() or None
    try:
        return await anyio.to_thread.run_sync(
            lambda: parse_spreadsheet(
                dl["bytes"],
                filename=dl["filename"],
                default_persona=run["persona"],
                sheet_name=selected_sheet,
                column_mapping=body.column_mapping,
                source_type="google_drive",
                source_url=dl["source_url"],
                auth_mode=dl["auth_mode"],
            )
        )
    except SheetImportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@app.post("/api/runs/{run_id}/test-cases/import/commit")
async def commit_imported_test_cases(
    run_id: str,
    body: ImportCommitRequest,
    db: DbDep,
) -> dict[str, Any]:
    run = await _require_run(db, run_id)
    _require_idle(run)

    used_ids: set[str] = (
        {str(tc["test_id"]) for tc in run["test_cases"] if tc.get("test_id")}
        if body.mode == "append"
        else set()
    )
    new_cases: list[dict[str, Any]] = []
    seq = 1
    for tc in body.test_cases:
        case = tc.model_dump(mode="json")
        case["id"] = None
        raw_tid = (case.get("test_id") or "").strip()
        if not raw_tid:
            while f"TC-IMP-{seq:02d}" in used_ids:
                seq += 1
            tid = f"TC-IMP-{seq:02d}"
            seq += 1
        elif raw_tid in used_ids:
            suffix = 2
            while f"{raw_tid}-{suffix}" in used_ids:
                suffix += 1
            tid = f"{raw_tid}-{suffix}"
        else:
            tid = raw_tid
        case["test_id"] = tid
        used_ids.add(tid)
        new_cases.append(case)

    incoming_reqs = [r.model_dump(mode="json") for r in body.requirements]
    updated_notes = _upsert_spec_note(run["spec_notes"], body.source_note)

    if body.mode == "replace":
        await db.clear_executions(run_id)
        await db.replace_test_cases(run_id, new_cases)
        update_fields: dict[str, Any] = {
            "spec_notes": updated_notes,
            "signoff": None,
            "flow_analysis": None,
            "status": "planned",
        }
        if incoming_reqs:
            update_fields["requirements"] = _dedup_requirements(incoming_reqs)
        await db.update_run_fields(run_id, **update_fields)
    else:
        combined = [*run["test_cases"], *new_cases]
        await db.replace_test_cases(run_id, combined)
        merged_reqs = _dedup_requirements([*run["requirements"], *incoming_reqs])
        update_fields = {
            "requirements": merged_reqs,
            "spec_notes": updated_notes,
        }
        if run["status"] == "draft":
            update_fields["status"] = "planned"
        elif run["status"] == "signed_off":
            update_fields["signoff"] = None
            update_fields["status"] = "completed" if run["executions"] else "planned"
        elif run["signoff"] is not None:
            update_fields["signoff"] = None
        await db.update_run_fields(run_id, **update_fields)

    return await _require_run(db, run_id)


# ---------------------------------------------------------------- generate (SSE)


@app.post("/api/runs/{run_id}/generate")
async def generate_test_cases(
    run_id: str,
    db: DbDep,
    retriever: RetrieverDep,
    llm_factory: LlmFactoryDep,
) -> StreamingResponse:
    run = await _require_run(db, run_id)
    _require_idle(run)
    pairing = ModelPairingConfig.model_validate(run["model_pairing"])
    previous_status = run["status"]
    await db.update_run_fields(run_id, status="generating")

    async def _stream() -> AsyncIterator[str]:
        events: list[dict[str, Any]] = []
        completed = False
        meter = TokenUsage()
        generation = stream_test_generation(
            run_id=run_id,
            title=run["title"],
            target_url=run["target_url"],
            preset=run["preset"],
            persona=run["persona"],
            pasted_spec=run["pasted_spec"],
            use_rag=run["use_rag"],
            feature_query=run["feature_query"],
            model_pairing=pairing,
            retriever=retriever if run["use_rag"] else None,
            llm_factory=llm_factory,
        )
        try:
            with metering(meter):
                async with aclosing(generation) as stream:
                    async for ev in stream:
                        if _persistable(ev):
                            events.append(ev)
                        if ev["event"] == "swarm.completed":
                            data = ev["data"]
                            await db.clear_executions(run_id)
                            await db.replace_test_cases(run_id, data["test_cases"])
                            await db.update_run_fields(
                                run_id,
                                requirements=data["requirements"],
                                spec_notes=data.get("spec_notes", []),
                                swarm_events=events,
                                signoff=None,
                                flow_analysis=None,
                                status="planned",
                                token_usage=add_phase_usage(run.get("token_usage"), "generate", meter),
                            )
                            completed = True
                        yield _sse(ev["event"], ev["data"])
            if not completed:
                yield _sse("error", {"detail": "Test generation ended without producing a suite."})
        except Exception as exc:  # noqa: BLE001
            yield _sse("error", {"detail": f"Test generation failed: {type(exc).__name__}: {exc}"})
        finally:
            if not completed:  # also runs on client disconnect, so the run never stays busy
                with anyio.CancelScope(shield=True):
                    await db.update_run_fields(
                        run_id,
                        status=previous_status,
                        swarm_events=events,
                        token_usage=add_phase_usage(run.get("token_usage"), "generate", meter),
                    )

    return _sse_response(_stream())


# ---------------------------------------------------------------- flow analyzer


@app.get("/api/runs/{run_id}/flows/estimate", response_model=FlowEstimate)
async def get_flow_estimate(run_id: str, db: DbDep) -> FlowEstimate:
    run = await _require_run(db, run_id)
    return estimate_flow_analysis(run)


@app.post("/api/runs/{run_id}/flows/analyze", response_model=FlowAnalysisResult)
async def run_flow_analysis(
    run_id: str,
    db: DbDep,
    llm_factory: LlmFactoryDep,
) -> FlowAnalysisResult:
    run = await _require_run(db, run_id)
    _require_idle(run)
    approved = [tc for tc in run["test_cases"] if tc["approved"]]
    if not approved:
        raise HTTPException(status_code=400, detail="Approve at least one test case before analyzing flows.")
    if run_id in _FLOW_ANALYSIS_RUNS:  # no await between check and add: atomic on the event loop
        raise HTTPException(status_code=409, detail="AI flow analysis is already running for this run.")
    _FLOW_ANALYSIS_RUNS.add(run_id)
    meter = TokenUsage()
    try:
        with metering(meter):
            result = await analyze_test_flows(run, llm_factory=llm_factory)
        await db.update_run_fields(run_id, flow_analysis=result.model_dump(mode="json"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"AI flow analysis failed: {type(exc).__name__}: {exc}"
        ) from exc
    finally:
        _FLOW_ANALYSIS_RUNS.discard(run_id)
        await _save_phase_usage(db, run, "flow_analysis", meter)
    return result


# ---------------------------------------------------------------- execute (SSE)


@app.post("/api/runs/{run_id}/execute")
async def execute_test_cases(
    run_id: str,
    body: ExecuteRequest,
    db: DbDep,
    artifacts_dir: ArtifactsDirDep,
    agent_builder: AgentBuilderDep,
    llm_factory: LlmFactoryDep,
) -> StreamingResponse:
    run = await _require_run(db, run_id)
    _require_idle(run)
    approved_by_id = {str(tc["id"]): tc for tc in run["test_cases"] if tc["approved"]}
    if body.test_case_ids is None:
        selected = [tc for tc in run["test_cases"] if tc["approved"]]
    else:
        seen_ids: set[str] = set()
        selected = []
        for cid in body.test_case_ids:
            if cid in approved_by_id and cid not in seen_ids:
                seen_ids.add(cid)
                selected.append(approved_by_id[cid])
    if not selected:
        raise HTTPException(status_code=400, detail="No test cases selected for execution.")

    pairing = ModelPairingConfig.model_validate(run["model_pairing"])
    password = body.login_password.get_secret_value() if body.login_password else None
    cfg = get_settings()
    resolved_dsn, dsn_error = _resolve_db_dsn(body.db_dsn, body.db_profile, cfg)
    is_sequential = body.execution_order == "sequential"
    stop_early = is_sequential and body.stop_on_failure

    # Non-browser cases (DB-only, API-only) run first, deterministically, without an LLM.
    db_only_cases = [tc for tc in selected if (tc.get("execution_mode") or "ui") in {"db_only", "api_only"}]
    ui_cases = [tc for tc in selected if (tc.get("execution_mode") or "ui") not in {"db_only", "api_only"}]
    tc_by_id = {str(tc["id"]): tc for tc in selected}

    fixtures_dir = _fixtures_dir(artifacts_dir, run_id)
    role_creds = [
        RoleCredential(role=c.role.strip(), username=c.username.strip(), password=c.password.get_secret_value())
        for c in body.role_credentials
        if c.role.strip() and c.username.strip()
    ]
    requests = [
        BrowserRunRequest.from_test_case(
            tc,
            start_url=run["target_url"],
            extra_allowed_hosts=run["extra_allowed_hosts"],
            headless=body.headless,
            readonly_mode=body.readonly_mode,
            max_steps=body.max_steps,
            ignore_https_errors=body.ignore_https_errors,
            full_page_screenshots=body.full_page_screenshots,
            mask_pii_screenshots=body.mask_pii_screenshots,
            fixtures_dir=str(fixtures_dir) if fixtures_dir.is_dir() else None,
            model_pairing=pairing,
            login_username=body.login_username or None,
            login_password=password,
            role_credentials=role_creds,
        )
        for tc in ui_cases
    ]
    # Sequential: keep the user's order across UI and non-UI cases (TC-01 UI -> TC-02 DB ...);
    # parallel: non-UI cases first, then the browser suite (unchanged).
    req_by_id = {r.test_case_id: r for r in requests}
    segments: list[tuple[bool, list[Any]]] = []
    if is_sequential:
        for tc in selected:
            is_ui = str(tc["id"]) in req_by_id
            item = req_by_id[str(tc["id"])] if is_ui else tc
            if segments and segments[-1][0] == is_ui:
                segments[-1][1].append(item)
            else:
                segments.append((is_ui, [item]))
    else:
        segments = [(False, db_only_cases), (True, requests)]
    # Rerun of a downstream case: start from values captured earlier by cases not being re-run.
    seed_ctx: dict[str, str] = {}
    if is_sequential:
        selected_ids = {str(tc["id"]) for tc in selected}
        ex_by_case = {str(ex["test_case_id"]): ex for ex in run.get("executions") or []}
        for tc in run["test_cases"]:
            ex = ex_by_case.get(str(tc["id"]))
            if ex and str(tc["id"]) not in selected_ids:
                seed_ctx.update(sanitize_captured_vars(ex.get("captured_vars")))
    previous_status = run["status"]
    await db.clear_executions(run_id, [tc["id"] for tc in selected])
    await db.update_run_fields(run_id, status="executing")
    run_artifacts_dir = artifacts_dir / run_id

    run_origin = origin_for_url(run["target_url"])
    playbook: SitePlaybook | None = None
    if ui_cases and run_origin:
        persisted = await db.list_site_memory(origin=run_origin)
        playbook = SitePlaybook(
            run_origin,
            initial_notes=[row["note"] for row in persisted],
        )

    async def _persist_playbook(new_notes: list[str]) -> None:
        if run_origin and new_notes:
            await db.upsert_site_memory(run_origin, new_notes)

    async def _stream() -> AsyncIterator[str]:
        events = list(run["swarm_events"])
        started_at: dict[str, str] = {}
        executed = 0
        finished = False
        halted_by_failure = False
        shared_ctx: dict[str, str] = dict(seed_ctx)  # sequential flow context (sanitized captured_vars)
        exec_meter, signoff_meter = TokenUsage(), TokenUsage()

        def _usage_totals() -> dict[str, Any]:
            totals = add_phase_usage(run.get("token_usage"), "execute", exec_meter)
            return add_phase_usage(totals, "signoff", signoff_meter)

        meter_cm = metering(exec_meter)
        meter_cm.__enter__()  # closed before sign-off so its call is billed to "signoff" only
        try:
            for seg_is_ui, seg_items in segments:
                if halted_by_failure:
                    break
                if not seg_is_ui:
                    for tc in seg_items:
                        tc_id = str(tc["id"])
                        test_id = str(tc["test_id"])
                        persona = str(tc.get("persona") or "")
                        db_exec_run_id = f"db_{uuid.uuid4().hex[:10]}"
                        started_iso = _now_iso()
                        started_at[tc_id] = started_iso
                        t0 = time.perf_counter()
                        is_api = (tc.get("execution_mode") or "ui") == "api_only"
                        worker = "api-verifier-1" if is_api else "db-verifier-1"
                        v_role = "API Verifier" if is_api else "DB Verifier"
                        v_model = "deterministic-http" if is_api else "deterministic-sql"
                        v_kind = "API" if is_api else "DB"

                        db_work_ev = {
                            "event": "swarm.agent_status",
                            "data": {
                                "agent": worker,
                                "role": v_role,
                                "model": v_model,
                                "status": "working",
                                "detail": f"Running {test_id}: {tc.get('title') or v_kind + ' verification'}",
                                "timestamp": started_iso,
                            },
                        }
                        events.append(db_work_ev)
                        yield _sse(db_work_ev["event"], db_work_ev["data"])

                        yield _sse(
                            "browser.started",
                            {
                                "run_id": db_exec_run_id,
                                "test_case_id": tc_id,
                                "test_id": test_id,
                                "worker_name": worker,
                                "persona": persona,
                                "start_url": run["target_url"],
                                "allowed_hosts": [],
                                "max_steps": 1,
                            },
                        )

                        if is_api:
                            post = await _evaluate_api_only(tc, run=run, body=body, password=password)
                        else:
                            post = await _evaluate_post_checks(
                                tc,
                                base_evidence="",
                                run=run,
                                body=body,
                                password=password,
                                resolved_dsn=resolved_dsn,
                                dsn_error=dsn_error,
                                cfg=cfg,
                                flow_context=shared_ctx,
                            )
                        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                        db_result = BrowserRunResult(
                            run_id=db_exec_run_id,
                            test_case_id=tc_id,
                            test_id=test_id,
                            worker_name=worker,
                            persona=persona,
                            outcome=post["outcome"],
                            failure_reason=post["failure_reason"],
                            steps_taken=0,
                            max_steps=1,
                            evidence_summary=post["evidence_summary"],
                            console_errors=[],
                            trajectory=[],
                            duration_ms=duration_ms,
                            final_screenshot_path=None,
                            deviation_notes=[],
                            network_summary=[],
                            blocker_action_needed=post["blocker_action_needed"],
                            db_check_results=post.get("db_check_results", []),
                            api_logs=post.get("api_logs", []),
                            api_check_results=post.get("api_check_results", []),
                        )
                        result_data = db_result.model_dump(mode="json")
                        await db.save_execution(run_id, {**result_data, "started_at": started_iso})
                        executed += 1

                        db_msg_ev = {
                            "event": "swarm.message",
                            "data": {
                                "sender": worker,
                                "recipient": "signoff-author",
                                "kind": "result" if result_data["outcome"] == "test_passed" else "warning",
                                "text": (
                                    f"{test_id} {v_kind} verification finished as {result_data['outcome']}: "
                                    f"{result_data['evidence_summary'][:140]}"
                                ),
                                "timestamp": _now_iso(),
                            },
                        }
                        events.append(db_msg_ev)
                        yield _sse(db_msg_ev["event"], db_msg_ev["data"])

                        yield _sse("browser.completed", result_data)

                        db_done_ev = {
                            "event": "swarm.agent_status",
                            "data": {
                                "agent": worker,
                                "role": v_role,
                                "model": v_model,
                                "status": "done",
                                "detail": f"Finished {test_id} ({result_data['outcome']})",
                                "timestamp": _now_iso(),
                            },
                        }
                        events.append(db_done_ev)
                        yield _sse(db_done_ev["event"], db_done_ev["data"])
                        if stop_early and result_data["outcome"] != "test_passed":
                            halted_by_failure = True
                            break

                else:
                    if shared_ctx:  # context from earlier segments of this sequential flow
                        seg_items = [
                            r.model_copy(update={"upstream_context": {**r.upstream_context, **shared_ctx}})
                            for r in seg_items
                        ]
                    suite = stream_parallel_suite(
                        seg_items,
                        agent_factory=lambda: agent_builder(run_artifacts_dir),
                        concurrency=effective_concurrency(pairing.provider, body.concurrency),
                        sequential=is_sequential,
                        stop_on_failure=stop_early,
                        playbook=playbook,
                        on_playbook_update=_persist_playbook if playbook is not None else None,
                    )
                    async with aclosing(suite) as stream:
                        async for ev in stream:
                            data = ev["data"]
                            if _persistable(ev):
                                events.append(ev)
                            elif ev["event"] == "browser.started":
                                started_at[data["test_case_id"]] = _now_iso()
                            elif ev["event"] == "browser.completed":
                                tc = tc_by_id.get(str(data.get("test_case_id") or ""))
                                api_logs = list(data.get("api_logs") or [])
                                data = {
                                    **data,
                                    "api_logs": api_logs,
                                    "api_check_results": list(data.get("api_check_results") or []),
                                }
                                original_ui_outcome = data.get("outcome")

                                # Step A: Evaluate deterministic API assertions against captured logs.
                                raw_api_checks = (
                                    list(tc.get("api_checks") or []) if tc is not None else []
                                )
                                api_failed = False
                                if raw_api_checks:
                                    api_results = evaluate_api_checks(raw_api_checks, api_logs)
                                    data["api_check_results"] = [
                                        r.model_dump(mode="json") for r in api_results
                                    ]
                                    if original_ui_outcome == "test_passed":
                                        failed_api = [r for r in api_results if not r.passed]
                                        if failed_api:
                                            api_failed = True
                                            fail_notes = [
                                                (
                                                    f"API check failed: {r.label} — "
                                                    f"expected {r.expected_summary}, "
                                                    f"actual {r.actual_summary}"
                                                    + (
                                                        f" ({r.error})"
                                                        if r.error and r.error not in r.actual_summary
                                                        else ""
                                                    )
                                                )
                                                for r in failed_api
                                            ]
                                            data["outcome"] = "bug_detected"
                                            data["evidence_summary"] = _append_evidence(
                                                str(data.get("evidence_summary") or ""),
                                                "; ".join(fail_notes),
                                            )
                                        else:
                                            data["evidence_summary"] = _append_evidence(
                                                str(data.get("evidence_summary") or ""),
                                                f"API checks passed ({len(api_results)}/{len(api_results)}).",
                                            )

                                # Step B: Evaluate read-only DB checks whenever original UI passed.
                                needs_db = tc is not None and (
                                    (tc.get("execution_mode") or "ui") == "ui_db"
                                    or bool(tc.get("db_checks"))
                                )
                                if needs_db and original_ui_outcome == "test_passed":
                                    assert tc is not None
                                    db_work_ev = {
                                        "event": "swarm.agent_status",
                                        "data": {
                                            "agent": "db-verifier-1",
                                            "role": "DB Verifier",
                                            "model": "deterministic-sql",
                                            "status": "working",
                                            "detail": f"Verifying DB state for {tc['test_id']}",
                                            "timestamp": _now_iso(),
                                        },
                                    }
                                    events.append(db_work_ev)
                                    yield _sse(db_work_ev["event"], db_work_ev["data"])

                                    post = await _evaluate_post_checks(
                                        tc,
                                        base_evidence=str(data.get("evidence_summary") or ""),
                                        run=run,
                                        body=body,
                                        password=password,
                                        resolved_dsn=resolved_dsn,
                                        dsn_error=dsn_error,
                                        cfg=cfg,
                                        flow_context={**shared_ctx, **(data.get("captured_vars") or {})},
                                    )
                                    if api_failed:
                                        combined_outcome = "bug_detected"
                                        combined_failure_reason = None
                                        combined_blocker = None
                                    else:
                                        combined_outcome = post["outcome"]
                                        combined_failure_reason = post["failure_reason"]
                                        combined_blocker = post["blocker_action_needed"]

                                    data = {
                                        **data,
                                        "outcome": combined_outcome,
                                        "failure_reason": combined_failure_reason,
                                        "blocker_action_needed": combined_blocker,
                                        "evidence_summary": post["evidence_summary"],
                                        "db_check_results": post["db_check_results"],
                                    }

                                    db_msg_ev = {
                                        "event": "swarm.message",
                                        "data": {
                                            "sender": "db-verifier-1",
                                            "recipient": "signoff-author",
                                            "kind": (
                                                "result"
                                                if post["outcome"] == "test_passed"
                                                else "warning"
                                            ),
                                            "text": (
                                                f"{tc['test_id']} post-UI DB checks -> "
                                                f"{post['outcome']}: "
                                                f"{post['evidence_summary'][:140]}"
                                            ),
                                            "timestamp": _now_iso(),
                                        },
                                    }
                                    events.append(db_msg_ev)
                                    yield _sse(db_msg_ev["event"], db_msg_ev["data"])

                                    db_done_ev = {
                                        "event": "swarm.agent_status",
                                        "data": {
                                            "agent": "db-verifier-1",
                                            "role": "DB Verifier",
                                            "model": "deterministic-sql",
                                            "status": "done",
                                            "detail": f"Verified {tc['test_id']} ({post['outcome']})",
                                            "timestamp": _now_iso(),
                                        },
                                    }
                                    events.append(db_done_ev)
                                    yield _sse(db_done_ev["event"], db_done_ev["data"])

                                await db.save_execution(
                                    run_id,
                                    {**data, "started_at": started_at.get(data["test_case_id"])},
                                )
                                executed += 1
                                if is_sequential:
                                    shared_ctx.update(data.get("captured_vars") or {})
                                    if stop_early and data.get("outcome") != "test_passed":
                                        halted_by_failure = True
                            yield _sse(ev["event"], data)

            meter_cm.__exit__(None, None, None)
            report: dict[str, Any] | None = None
            if executed > 0:
                fresh_run = await db.get_run(run_id)
                assert fresh_run is not None
                working_ev = {
                    "event": "swarm.agent_status",
                    "data": {
                        "agent": "signoff-author",
                        "role": "Sign-Off Author",
                        "model": pairing.signoff_model,
                        "status": "working",
                        "detail": "Synthesizing sign-off summary...",
                        "timestamp": _now_iso(),
                    },
                }
                events.append(working_ev)
                yield _sse(working_ev["event"], working_ev["data"])

                with metering(signoff_meter):
                    report = await generate_signoff_report(fresh_run, llm_factory=llm_factory)
                done_ev = {
                    "event": "swarm.agent_status",
                    "data": {
                        "agent": "signoff-author",
                        "role": "Sign-Off Author",
                        "model": pairing.signoff_model,
                        "status": "done",
                        "detail": f"Verdict {report['verdict']}",
                        "timestamp": _now_iso(),
                    },
                }
                events.append(done_ev)
                yield _sse(done_ev["event"], done_ev["data"])

            await db.update_run_fields(
                run_id,
                status="completed",
                swarm_events=events,
                signoff=report,
                token_usage=_usage_totals(),
            )
            finished = True
            if report is not None:
                yield _sse("signoff.completed", {"run_id": run_id, "verdict": report["verdict"]})
            yield _sse(
                "execution.completed",
                {"run_id": run_id, "status": "completed", "executed": executed},
            )
        except Exception as exc:  # noqa: BLE001
            detail = f"Execution failed: {type(exc).__name__}: {exc}"
            if resolved_dsn and resolved_dsn in detail:
                detail = detail.replace(resolved_dsn, mask_dsn(resolved_dsn))
            if password and password in detail:
                detail = detail.replace(password, "[REDACTED]")
            yield _sse("error", {"detail": detail})
        finally:
            meter_cm.__exit__(None, None, None)  # no-op if already closed
            if not finished:  # also runs on client disconnect, so the run never stays busy
                status = "completed" if executed else previous_status
                with anyio.CancelScope(shield=True):
                    await db.update_run_fields(
                        run_id,
                        status=status,
                        swarm_events=events,
                        signoff=None,
                        token_usage=_usage_totals(),
                    )

    return _sse_response(_stream())


# ---------------------------------------------------------------- sign-off


@app.post("/api/runs/{run_id}/signoff")
async def signoff_run(run_id: str, db: DbDep, llm_factory: LlmFactoryDep) -> dict[str, Any]:
    run = await _require_run(db, run_id)
    _require_idle(run)
    meter = TokenUsage()
    try:
        with metering(meter):
            report = await generate_signoff_report(run, llm_factory=llm_factory)
    finally:
        await _save_phase_usage(db, run, "signoff", meter)
    await db.update_run_fields(run_id, signoff=report, status="signed_off")
    return report


# ---------------------------------------------------------------- exports & deliverables


@app.post("/api/runs/{run_id}/export/sheet")
async def export_run_sheet(
    run_id: str,
    body: SheetExportRequest,
    db: DbDep,
) -> Response:
    run = await _require_run(db, run_id)
    slug = _safe_slug(body.project_name or run["title"])
    if body.format == "csv":
        content = export_csv(run).encode("utf-8")
        media_type = "text/csv; charset=utf-8"
        filename = f"{slug}-sit-script.csv"
    else:
        content = export_xlsx(
            run,
            project_name=body.project_name,
            project_no=body.project_no,
            created_by=body.created_by,
        )
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = f"{slug}-sit-script.xlsx"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/runs/{run_id}/export/google-sheets")
async def export_run_google_sheets(
    run_id: str,
    body: ExportMetaBody,
    db: DbDep,
) -> dict[str, str]:
    run = await _require_run(db, run_id)
    xlsx_bytes = export_xlsx(
        run,
        project_name=body.project_name,
        project_no=body.project_no,
        created_by=body.created_by,
    )
    sheet_title = f"{(body.project_name or run['title'] or run_id).strip()} - SIT Script"
    try:
        return await anyio.to_thread.run_sync(
            lambda: upload_xlsx_as_google_sheet(xlsx_bytes, title=sheet_title)
        )
    except GoogleSheetsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@app.post("/api/runs/{run_id}/export/signoff")
async def export_run_signoff(
    run_id: str,
    body: SignoffExportRequest,
    db: DbDep,
) -> Response:
    run = await _require_run(db, run_id)
    report = run.get("signoff")
    if not report:
        facts = compute_signoff_facts(run)
        summary, note = _fallback_narrative(facts)
        report = {
            **facts,
            "executive_summary": summary,
            "release_recommendation_note": note,
            "llm_used": False,
            "generated_at": _now_iso(),
        }
        report["markdown_report"] = render_markdown(run, report)

    slug = _safe_slug(body.project_name or run["title"])
    if body.format == "md":
        md = report.get("markdown_report") or render_markdown(run, report)
        content = md.encode("utf-8")
        media_type = "text/markdown; charset=utf-8"
    elif body.format == "docx":
        content = render_signoff_docx(
            run,
            report,
            project_name=body.project_name,
            project_no=body.project_no,
            created_by=body.created_by,
        )
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        content = await render_signoff_pdf(
            run,
            report,
            project_name=body.project_name,
            project_no=body.project_no,
            created_by=body.created_by,
        )
        media_type = "application/pdf"

    filename = f"{slug}-sit-signoff.{body.format}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/runs/{run_id}/export/evidence")
async def export_run_evidence(
    run_id: str,
    body: EvidenceExportRequest,
    db: DbDep,
    artifacts_dir: ArtifactsDirDep,
) -> Response:
    run = await _require_run(db, run_id)
    slug = _safe_slug(body.project_name or run["title"])
    if body.format == "docx":
        content = render_evidence_docx(
            run,
            artifacts_dir=artifacts_dir,
            screenshot_mode=body.screenshot_mode,
            project_name=body.project_name,
            project_no=body.project_no,
            created_by=body.created_by,
        )
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        content = await render_evidence_pdf(
            run,
            artifacts_dir=artifacts_dir,
            screenshot_mode=body.screenshot_mode,
            project_name=body.project_name,
            project_no=body.project_no,
            created_by=body.created_by,
        )
        media_type = "application/pdf"

    filename = f"{slug}-sit-evidence.{body.format}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------- artifacts


@app.get("/api/artifacts/{run_id}/{filename:path}")
def get_artifact(run_id: str, filename: str, artifacts_dir: ArtifactsDirDep) -> FileResponse:
    if not _SAFE_RUN_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run id.")
    root = artifacts_dir.resolve()
    run_root = (root / run_id).resolve()
    target = (run_root / filename).resolve()
    if (
        not run_root.is_relative_to(root)
        or not target.is_relative_to(run_root)
        or target.suffix.lower() != ".webp"
    ):
        raise HTTPException(status_code=400, detail="Invalid artifact path.")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Artifact not found.")
    return FileResponse(target, media_type="image/webp")
