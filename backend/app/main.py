"""FastAPI entrypoint for the local QA-Copilot SIT workflow."""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing, asynccontextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

import anyio
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel, Field, SecretStr, field_validator

from app.agents.graph import stream_test_generation
from app.agents.schemas import Severity
from app.browser.agent import PlaywrightBrowserAgent, stream_parallel_suite
from app.browser.schemas import BrowserRunRequest
from app.core.cli_llm import create_cli_model
from app.core.config import (
    ModelPairingConfig,
    get_provider_catalog,
    get_settings,
    is_provider_available,
)
from app.core.db import SitDatabase
from app.rag.corpus_gen import generate_demo_corpus
from app.rag.ingest import ingest_corpus, ingest_custom_spec
from app.rag.retriever import HybridRetriever
from app.rag.schemas import CustomSpecUploadRequest, SearchRequest, SearchResponse
from app.signoff.generator import generate_signoff_report

_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_BUSY_STATUSES = {"generating", "executing"}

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


app = FastAPI(title="QA-Copilot", version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------- request bodies


def _check_http_url(value: str) -> str:
    parsed = urlparse(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("target_url must be an absolute http(s) URL")
    return value.strip()


class RunCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    preset: Literal["saucedemo", "custom"] = "custom"
    target_url: str | None = None
    extra_allowed_hosts: list[str] = Field(default_factory=list)
    pasted_spec: str = ""
    use_rag: bool = False
    feature_query: str = ""
    persona: str = "standard_user"
    model_pairing: ModelPairingConfig | None = None

    @field_validator("target_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return _check_http_url(v) if v else None


class RunUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    preset: Literal["saucedemo", "custom"] | None = None
    target_url: str | None = None
    extra_allowed_hosts: list[str] | None = None
    pasted_spec: str | None = None
    use_rag: bool | None = None
    feature_query: str | None = None
    persona: str | None = None
    model_pairing: ModelPairingConfig | None = None

    @field_validator("target_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return _check_http_url(v) if v else None


class TestCaseIn(BaseModel):
    id: str | None = None
    test_id: str | None = None
    dimension: str = "manual"
    title: str = Field(..., min_length=1, max_length=300)
    severity: Severity = "high"
    persona: str = "standard_user"
    preconditions: str = ""
    navigation_goal: str = Field(..., min_length=5)
    expected_observable_assertion: str = Field(..., min_length=5)
    source_req_ids: list[str] = Field(default_factory=list)
    approved: bool = True
    review_note: str = ""


class TestCasesReplace(BaseModel):
    test_cases: list[TestCaseIn]


class ExecuteRequest(BaseModel):
    test_case_ids: list[str] | None = None
    concurrency: int = Field(default=2, ge=1, le=3)
    headless: bool = True
    # Transient credentials: used for this request only, never persisted or echoed.
    login_username: str | None = None
    login_password: SecretStr | None = None


class IngestRequest(BaseModel):
    recreate: bool = False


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


# ---------------------------------------------------------------- health & providers


@app.get("/health")
def health(request: Request) -> dict[str, Any]:
    # Resolved inside try (honouring test overrides): a locked/missing store reports null, not 500.
    make_retriever = request.app.dependency_overrides.get(get_retriever, get_retriever)
    try:
        points: int | None = make_retriever().collection_points_count()
    except Exception:  # noqa: BLE001
        points = None
    return {
        "status": "ok",
        "providers": {
            "claude_code": is_provider_available("claude_code"),
            "agy": is_provider_available("agy"),
        },
        "qdrant_points": points,
        "default_pairing": get_settings().default_model_pairing().model_dump(mode="json"),
    }


@app.get("/api/providers")
def providers() -> dict[str, object]:
    return get_provider_catalog()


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


@app.post("/api/runs", status_code=201)
async def create_run(body: RunCreate, db: DbDep) -> dict[str, Any]:
    settings = get_settings()
    if body.preset == "saucedemo":
        target_url = settings.saucedemo_base_url
    elif body.target_url:
        target_url = body.target_url
    else:
        raise HTTPException(status_code=422, detail="target_url is required for custom runs.")
    pairing = body.model_pairing or settings.default_model_pairing()
    payload = body.model_dump(exclude={"target_url", "model_pairing"})
    return await db.create_run(
        {**payload, "target_url": target_url, "model_pairing": pairing.model_dump(mode="json")}
    )


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str, db: DbDep) -> dict[str, Any]:
    return await _require_run(db, run_id)


@app.patch("/api/runs/{run_id}")
async def update_run(run_id: str, body: RunUpdate, db: DbDep) -> dict[str, Any]:
    run = await _require_run(db, run_id)
    _require_idle(run)
    fields = body.model_dump(exclude_unset=True, exclude_none=True, mode="json")
    if fields.get("preset") == "saucedemo":
        fields["target_url"] = get_settings().saucedemo_base_url
    await db.update_run_fields(run_id, **fields)
    return await _require_run(db, run_id)


@app.delete("/api/runs/{run_id}")
async def delete_run(run_id: str, db: DbDep, artifacts_dir: ArtifactsDirDep) -> dict[str, bool]:
    if not await db.delete_run(run_id):
        raise HTTPException(status_code=404, detail="Run not found")
    if _SAFE_RUN_ID_RE.match(run_id):
        shutil.rmtree(artifacts_dir / run_id, ignore_errors=True)
    return {"deleted": True}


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
        case = tc.model_dump()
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
                            swarm_events=events,
                            signoff=None,
                            status="planned",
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
                    await db.update_run_fields(run_id, status=previous_status, swarm_events=events)

    return _sse_response(_stream())


# ---------------------------------------------------------------- execute (SSE)


@app.post("/api/runs/{run_id}/execute")
async def execute_test_cases(
    run_id: str,
    body: ExecuteRequest,
    db: DbDep,
    artifacts_dir: ArtifactsDirDep,
    agent_builder: AgentBuilderDep,
) -> StreamingResponse:
    run = await _require_run(db, run_id)
    _require_idle(run)
    wanted = set(body.test_case_ids or [])
    selected = [  # only approved cases count in the sign-off, so only they may run
        tc
        for tc in run["test_cases"]
        if tc["approved"] and (body.test_case_ids is None or tc["id"] in wanted)
    ]
    if not selected:
        raise HTTPException(status_code=400, detail="No test cases selected for execution.")

    pairing = ModelPairingConfig.model_validate(run["model_pairing"])
    password = body.login_password.get_secret_value() if body.login_password else None
    requests = [
        BrowserRunRequest.from_test_case(
            tc,
            start_url=run["target_url"],
            extra_allowed_hosts=run["extra_allowed_hosts"],
            headless=body.headless,
            model_pairing=pairing,
            login_username=body.login_username or None,
            login_password=password,
        )
        for tc in selected
    ]
    previous_status = run["status"]
    await db.clear_executions(run_id, [tc["id"] for tc in selected])
    await db.update_run_fields(run_id, status="executing")
    run_artifacts_dir = artifacts_dir / run_id

    async def _stream() -> AsyncIterator[str]:
        events = list(run["swarm_events"])
        started_at: dict[str, str] = {}
        executed = 0
        finished = False
        suite = stream_parallel_suite(
            requests,
            agent_factory=lambda: agent_builder(run_artifacts_dir),
            concurrency=effective_concurrency(pairing.provider, body.concurrency),
        )
        try:
            async with aclosing(suite) as stream:
                async for ev in stream:
                    data = ev["data"]
                    if _persistable(ev):
                        events.append(ev)
                    elif ev["event"] == "browser.started":
                        started_at[data["test_case_id"]] = _now_iso()
                    elif ev["event"] == "browser.completed":
                        await db.save_execution(
                            run_id,
                            {**data, "started_at": started_at.get(data["test_case_id"])},
                        )
                        executed += 1
                    yield _sse(ev["event"], data)
            await db.update_run_fields(
                run_id, status="completed", swarm_events=events, signoff=None
            )
            finished = True
            yield _sse(
                "execution.completed",
                {"run_id": run_id, "status": "completed", "executed": executed},
            )
        except Exception as exc:  # noqa: BLE001
            yield _sse("error", {"detail": f"Execution failed: {type(exc).__name__}: {exc}"})
        finally:
            if not finished:  # also runs on client disconnect, so the run never stays busy
                status = "completed" if executed else previous_status
                with anyio.CancelScope(shield=True):
                    await db.update_run_fields(
                        run_id, status=status, swarm_events=events, signoff=None
                    )

    return _sse_response(_stream())


# ---------------------------------------------------------------- sign-off


@app.post("/api/runs/{run_id}/signoff")
async def signoff_run(run_id: str, db: DbDep, llm_factory: LlmFactoryDep) -> dict[str, Any]:
    run = await _require_run(db, run_id)
    _require_idle(run)
    report = await generate_signoff_report(run, llm_factory=llm_factory)
    await db.update_run_fields(run_id, signoff=report, status="signed_off")
    return report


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
