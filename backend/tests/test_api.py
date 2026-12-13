"""Offline FastAPI lifecycle test: create -> generate -> edit -> execute -> signoff -> delete."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from PIL import Image

from app.agents.schemas import ReviewLLMOutput, WriterBatch
from app.agents.schemas import TestCaseDraft as CaseDraft
from app.browser.schemas import BrowserRunRequest, BrowserRunResult, StepRecord
from app.core.db import SitDatabase
from app.main import (
    app,
    effective_concurrency,
    get_agent_builder,
    get_artifacts_dir,
    get_db,
    get_llm_factory,
    get_retriever,
)
from app.signoff.generator import SignoffNarrative

SECRET = "s3cret-Transient-pw"
SPEC = "## REQ-LOGIN-01 Login\nA registered user can log in and sees the product list.\n"


class FakeLLM:
    """Duck-typed chat model: returns canned structured outputs per schema."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def with_structured_output(self, schema: Any, **_: Any) -> RunnableLambda:
        self.calls.append(schema.__name__)
        n = len(self.calls)

        def _answer(_msgs: Any) -> Any:
            if schema is WriterBatch:
                return WriterBatch(
                    test_cases=[
                        CaseDraft(
                            test_id="X",
                            dimension="happy_path",
                            title=f"Generated case {n}",
                            severity="high",
                            persona="standard_user",
                            navigation_goal="Log in with the standard user and open products.",
                            expected_observable_assertion="The product list is visible.",
                            source_req_ids=["REQ-LOGIN-01"],
                        )
                    ]
                )
            if schema is ReviewLLMOutput:
                return ReviewLLMOutput(passed=True)
            if schema is SignoffNarrative:
                return SignoffNarrative(
                    executive_summary=["One.", "Two.", "Three.", "Four."],
                    release_recommendation_note="Fix the medium defect first.",
                )
            raise AssertionError(f"unexpected schema {schema}")

        async def _aanswer(msgs: Any) -> Any:
            return _answer(msgs)

        return RunnableLambda(_answer, afunc=_aanswer)


class FakeAgent:
    """Stands in for PlaywrightBrowserAgent: writes a real WebP and fails manual cases."""

    seen: ClassVar[list[BrowserRunRequest]] = []

    def __init__(self, artifacts_dir: Path, project_root: Path) -> None:
        self.artifacts_dir = artifacts_dir
        self.project_root = project_root

    async def stream_run(self, request: BrowserRunRequest) -> AsyncIterator[dict[str, Any]]:
        FakeAgent.seen.append(request)
        browser_run = f"run_{request.test_case_id}"
        shot = self.artifacts_dir / "runs" / browser_run / "step_01.webp"
        shot.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), "red").save(shot, format="WEBP")
        shot_rel = shot.relative_to(self.project_root).as_posix()
        yield {"event": "browser.started", "data": {"run_id": browser_run, "test_case_id": request.test_case_id}}
        await asyncio.sleep(0)
        step = StepRecord(
            step=1,
            url="http://localhost/app",
            action="finish",
            thought="Checked the page.",
            outcome="in_progress",
            screenshot_path=shot_rel,
        )
        yield {"event": "browser.step_completed", "data": {"run_id": browser_run, **step.model_dump()}}
        failed = request.test_id.startswith("TC-MAN")
        result = BrowserRunResult(
            run_id=browser_run,
            test_case_id=request.test_case_id,
            test_id=request.test_id,
            worker_name=request.worker_name,
            persona=request.persona,
            outcome="bug_detected" if failed else "test_passed",
            steps_taken=1,
            max_steps=15,
            evidence_summary="Total mismatch on checkout." if failed else "List visible.",
            trajectory=[step],
            final_screenshot_path=shot_rel,
        )
        yield {"event": "browser.completed", "data": result.model_dump(mode="json")}


class FakeRetriever:
    def collection_points_count(self) -> int:
        return 0


def _locked_qdrant() -> FakeRetriever:
    raise RuntimeError("Storage folder is already accessed by another instance of Qdrant client")


def _events(text: str) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    db = SitDatabase(tmp_path / "test.sqlite")
    asyncio.run(db.init())
    artifacts = tmp_path / "artifacts"
    llm = FakeLLM()
    FakeAgent.seen = []
    app.dependency_overrides = {
        get_db: lambda: db,
        get_retriever: lambda: FakeRetriever(),
        get_llm_factory: lambda: lambda *a, **k: llm,
        get_artifacts_dir: lambda: artifacts,
        get_agent_builder: lambda: lambda d: FakeAgent(d, tmp_path),
    }
    yield TestClient(app)
    app.dependency_overrides = {}


def test_full_run_lifecycle(client: TestClient, tmp_path: Path) -> None:
    assert client.get("/health").json()["qdrant_points"] == 0
    app.dependency_overrides[get_retriever] = _locked_qdrant
    health = client.get("/health")
    assert health.status_code == 200 and health.json()["qdrant_points"] is None
    app.dependency_overrides[get_retriever] = lambda: FakeRetriever()
    assert client.post("/api/runs", json={"title": "No URL"}).status_code == 422
    assert client.post("/api/runs", json={"title": "Bad", "target_url": "ftp://x"}).status_code == 422

    created = client.post(
        "/api/runs",
        json={"title": "Login SIT", "target_url": "http://localhost:5000", "pasted_spec": SPEC},
    )
    assert created.status_code == 201
    run = created.json()
    rid = run["id"]
    assert run["status"] == "draft"
    assert client.get("/api/runs").json()[0]["id"] == rid
    assert client.get("/api/runs/missing").status_code == 404

    patched = client.patch(f"/api/runs/{rid}", json={"title": "Login SIT v2"}).json()
    assert patched["title"] == "Login SIT v2"

    # Generate (real LangGraph swarm, fake LLM)
    gen = client.post(f"/api/runs/{rid}/generate")
    assert gen.headers["content-type"].startswith("text/event-stream")
    names = [name for name, _ in _events(gen.text)]
    assert names[-1] == "swarm.completed"
    assert "swarm.agent_status" in names and "swarm.message" in names
    run = client.get(f"/api/runs/{rid}").json()
    assert run["status"] == "planned"
    assert [r["req_id"] for r in run["requirements"]] == ["REQ-LOGIN-01"]
    assert len(run["test_cases"]) == 3
    assert run["swarm_events"] and all(e["event"].startswith("swarm.") for e in run["swarm_events"])

    # Human-in-the-loop edit: skip one, add a manual medium case
    cases = run["test_cases"]
    cases[2]["approved"] = False
    cases.append(
        {
            "title": "Manual checkout total",
            "severity": "medium",
            "navigation_goal": "Add an item and open checkout overview.",
            "expected_observable_assertion": "Total equals item price plus tax.",
            "source_req_ids": ["REQ-LOGIN-01"],
        }
    )
    url = f"/api/runs/{rid}/test-cases"
    dup = client.put(url, json={"test_cases": [*cases, {**cases[0], "test_id": "TC-DUP"}]})
    assert dup.status_code == 422  # duplicate id -> 4xx, not an sqlite IntegrityError 500
    foreign = client.put(url, json={"test_cases": [{**cases[0], "id": "tc_other_run"}]})
    assert foreign.status_code == 422
    run = client.put(url, json={"test_cases": cases}).json()
    assert len(run["test_cases"]) == 4
    assert run["test_cases"][3]["test_id"] == "TC-MAN-01"
    assert run["test_cases"][3]["dimension"] == "manual"

    # Unapproved cases never run, even when named explicitly (they would not count in sign-off)
    skipped_only = {"test_case_ids": [run["test_cases"][2]["id"]]}
    assert client.post(f"/api/runs/{rid}/execute", json=skipped_only).status_code == 400

    # Execute approved cases in parallel with transient credentials
    ex = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 2, "login_username": "qa_user", "login_password": SECRET},
    )
    assert ex.status_code == 200
    assert SECRET not in ex.text
    events = _events(ex.text)
    assert events[-1] == ("execution.completed", {"run_id": rid, "status": "completed", "executed": 3})
    assert sum(1 for name, _ in events if name == "browser.completed") == 3
    assert {r.login_password for r in FakeAgent.seen} == {SECRET}
    assert {r.worker_name for r in FakeAgent.seen} <= {"browser-runner-1", "browser-runner-2"}

    run = client.get(f"/api/runs/{rid}").json()
    assert run["status"] == "completed"
    assert sorted(e["outcome"] for e in run["executions"]) == ["bug_detected", "test_passed", "test_passed"]
    assert SECRET.encode() not in (tmp_path / "test.sqlite").read_bytes()

    # Sign-off: medium failure + skipped case -> CONDITIONAL_GO, computed from real executions
    report = client.post(f"/api/runs/{rid}/signoff").json()
    assert report["verdict"] == "CONDITIONAL_GO"
    assert report["counts"]["executed"] == 3 and report["counts"]["failed"] == 1
    assert report["llm_used"] is True
    run = client.get(f"/api/runs/{rid}").json()
    assert run["status"] == "signed_off" and run["signoff"]["verdict"] == "CONDITIONAL_GO"

    # Artifacts: real screenshot served; traversal / wrong type rejected
    shot = run["executions"][0]["final_screenshot_path"]
    assert shot.startswith(f"artifacts/{rid}/")
    img = client.get(f"/api/{shot}")
    assert img.status_code == 200 and img.headers["content-type"] == "image/webp"
    outside = tmp_path / "artifacts" / "other_run" / "x.webp"
    outside.parent.mkdir(parents=True)
    outside.write_bytes(b"secret")
    (tmp_path / "artifacts" / rid / "notes.txt").write_text("x")
    for bad in (
        f"/api/artifacts/{rid}/..%2Fother_run%2Fx.webp",
        f"/api/artifacts/{rid}/..%2F..%2Ftest.sqlite",
        "/api/artifacts/..%2Fother_run/x.webp",
        f"/api/artifacts/{rid}/notes.txt",
    ):
        assert client.get(bad).status_code in {400, 404}, bad
    assert client.get(f"/api/artifacts/{rid}/runs/nope.webp").status_code == 404

    # Delete removes run and its artifacts
    assert client.delete(f"/api/runs/{rid}").json() == {"deleted": True}
    assert client.get(f"/api/runs/{rid}").status_code == 404
    assert not (tmp_path / "artifacts" / rid).exists()
    assert client.delete(f"/api/runs/{rid}").status_code == 404


def test_execute_rejects_empty_selection_and_busy_runs(client: TestClient) -> None:
    rid = client.post("/api/runs", json={"title": "Demo", "preset": "saucedemo"}).json()["id"]
    assert client.get(f"/api/runs/{rid}").json()["target_url"].startswith("https://")
    assert client.post(f"/api/runs/{rid}/execute", json={}).status_code == 400
    assert client.post(f"/api/runs/{rid}/execute", json={"concurrency": 4}).status_code == 422

    db = app.dependency_overrides[get_db]()
    asyncio.run(db.update_run_fields(rid, status="executing"))
    assert client.post(f"/api/runs/{rid}/generate").status_code == 409
    assert client.patch(f"/api/runs/{rid}", json={"title": "x"}).status_code == 409


def test_agy_runs_one_browser_at_a_time() -> None:
    assert effective_concurrency("agy", 3) == 1
    assert effective_concurrency("claude_code", 3) == 3
