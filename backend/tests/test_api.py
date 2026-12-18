"""Offline FastAPI lifecycle test: create -> generate -> edit -> execute -> signoff -> delete."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, ClassVar

import aiosqlite
import pymupdf
import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from PIL import Image

from app.agents.schemas import ReviewLLMOutput, SpecNote, WriterBatch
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
                return ReviewLLMOutput(
                    passed=True,
                    spec_notes=[
                        SpecNote(
                            kind="assumption",
                            label="Session timeout",
                            detail="Assumed standard session remains active across product navigation.",
                        )
                    ],
                )
            if schema is CaseDraft:
                return CaseDraft(
                    test_id="TC-HP-01",
                    dimension="happy_path",
                    title="Refined login verification",
                    severity="high",
                    persona="standard_user",
                    navigation_goal="Open login page, submit valid credentials, and confirm inventory catalog.",
                    expected_observable_assertion="The 'Products' header and 6 inventory items are displayed.",
                    source_req_ids=["REQ-LOGIN-01"],
                )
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
    yield TestClient(app, base_url="http://localhost")
    app.dependency_overrides = {}


def test_full_run_lifecycle(client: TestClient, tmp_path: Path) -> None:
    health_ok = client.get("/health").json()
    assert health_ok["qdrant_points"] == 0
    assert "jira" in health_ok
    assert "google_sheets" in health_ok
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
    assert run["spec_notes"] == []
    assert client.get("/api/runs").json()[0]["id"] == rid
    assert client.get("/api/runs/missing").status_code == 404

    patched = client.patch(
        f"/api/runs/{rid}",
        json={
            "title": "Login SIT v2",
            "spec_notes": [{"kind": "source", "label": "Spec", "detail": "Synthetic spec"}],
        },
    ).json()
    assert patched["title"] == "Login SIT v2"
    assert len(patched["spec_notes"]) == 1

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
    assert len(run["spec_notes"]) == 1
    assert run["swarm_events"] and all(e["event"].startswith("swarm.") for e in run["swarm_events"])

    # Pre-execution sheet export works on planned run & CORS exposes Content-Disposition
    pre_xlsx = client.post(
        f"/api/runs/{rid}/export/sheet",
        json={"format": "xlsx"},
        headers={"Origin": "http://localhost:3000"},
    )
    assert pre_xlsx.status_code == 200
    assert pre_xlsx.content.startswith(b"PK")
    assert "attachment;" in pre_xlsx.headers["content-disposition"]
    assert "-sit-script.xlsx" in pre_xlsx.headers["content-disposition"]
    assert "content-disposition" in pre_xlsx.headers.get("access-control-expose-headers", "").lower()

    pre_csv = client.post(f"/api/runs/{rid}/export/sheet", json={"format": "csv"})
    assert pre_csv.status_code == 200
    assert pre_csv.content.startswith(b"\xef\xbb\xbf")

    # Pre-signoff export falls back to deterministic facts + _fallback_narrative
    fallback_md = client.post(f"/api/runs/{rid}/export/signoff", json={"format": "md"})
    assert fallback_md.status_code == 200
    assert "# SIT Sign-Off:" in fallback_md.text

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
    assert events[-2] == ("signoff.completed", {"run_id": rid, "verdict": "CONDITIONAL_GO"})
    assert events[-1] == ("execution.completed", {"run_id": rid, "status": "completed", "executed": 3})
    assert sum(1 for name, _ in events if name == "browser.completed") == 3
    assert {r.login_password for r in FakeAgent.seen} == {SECRET}
    assert {r.worker_name for r in FakeAgent.seen} <= {"browser-runner-1", "browser-runner-2"}

    run = client.get(f"/api/runs/{rid}").json()
    assert run["status"] == "completed"
    assert run["signoff"] is not None
    assert run["signoff"]["verdict"] == "CONDITIONAL_GO"
    assert sorted(e["outcome"] for e in run["executions"]) == ["bug_detected", "test_passed", "test_passed"]
    assert SECRET.encode() not in (tmp_path / "test.sqlite").read_bytes()

    # Post-execution document exports (signoff + evidence in docx/pdf)
    so_docx = client.post(
        f"/api/runs/{rid}/export/signoff",
        json={"format": "docx", "project_name": "SwagLabs Demo", "project_no": "PRJ-01", "created_by": "QA"},
    )
    assert so_docx.status_code == 200 and so_docx.content.startswith(b"PK")
    so_pdf = client.post(f"/api/runs/{rid}/export/signoff", json={"format": "pdf"})
    assert so_pdf.status_code == 200 and so_pdf.content.startswith(b"%PDF-")

    ev_docx = client.post(
        f"/api/runs/{rid}/export/evidence",
        json={"format": "docx", "screenshot_mode": "all"},
    )
    assert ev_docx.status_code == 200 and ev_docx.content.startswith(b"PK")
    ev_pdf = client.post(
        f"/api/runs/{rid}/export/evidence",
        json={"format": "pdf", "screenshot_mode": "key"},
    )
    assert ev_pdf.status_code == 200 and ev_pdf.content.startswith(b"%PDF-")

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


def test_sqlite_migration_adds_spec_notes_json(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.sqlite"

    async def _create_legacy_and_migrate() -> None:
        async with aiosqlite.connect(db_path) as conn:
            await conn.execute(
                """
                CREATE TABLE sit_runs (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    target_url TEXT NOT NULL,
                    preset TEXT NOT NULL DEFAULT 'custom',
                    extra_allowed_hosts_json TEXT NOT NULL DEFAULT '[]',
                    pasted_spec TEXT NOT NULL DEFAULT '',
                    use_rag INTEGER NOT NULL DEFAULT 0,
                    feature_query TEXT NOT NULL DEFAULT '',
                    persona TEXT NOT NULL DEFAULT 'standard_user',
                    model_pairing_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft',
                    requirements_json TEXT NOT NULL DEFAULT '[]',
                    swarm_events_json TEXT NOT NULL DEFAULT '[]',
                    signoff_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await conn.execute(
                """
                INSERT INTO sit_runs (
                    id, title, target_url, model_pairing_json, created_at, updated_at
                ) VALUES ('sit_legacy', 'Legacy Run', 'http://localhost:5000', '{}', '2026-01-01', '2026-01-01')
                """
            )
            await conn.commit()

        db = SitDatabase(db_path)
        await db.init()
        async with aiosqlite.connect(db_path) as conn:
            cur = await conn.execute("PRAGMA table_info(sit_runs);")
            cols = {row[1] for row in await cur.fetchall()}
        assert "spec_notes_json" in cols

        loaded = await db.get_run("sit_legacy")
        assert loaded is not None and loaded["spec_notes"] == []
        await db.update_run_fields(
            "sit_legacy",
            spec_notes=[{"kind": "assumption", "label": "Migrated", "detail": "Works cleanly"}],
        )
        reloaded = await db.get_run("sit_legacy")
        assert reloaded is not None and reloaded["spec_notes"][0]["label"] == "Migrated"

    asyncio.run(_create_legacy_and_migrate())


def test_jira_pdf_google_and_regenerate_endpoints(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Jira: 501 when unconfigured, 200 when fetch_issue returns data
    assert client.get("/api/jira/issue", params={"key": "DEMO-101"}).status_code == 501
    monkeypatch.setattr(
        "app.main.fetch_issue",
        lambda key: {
            "story_key": "DEMO-101",
            "story_title": "SwagLabs Login",
            "story_url": "https://example.atlassian.net/browse/DEMO-101",
            "markdown_spec": "# DEMO-101 SwagLabs Login\n\nUsers sign in.",
            "warnings": [],
        },
    )
    jira_res = client.get("/api/jira/issue", params={"key": "DEMO-101"})
    assert jira_res.status_code == 200
    assert jira_res.json()["story_key"] == "DEMO-101"

    # PDF import: valid synthetic PDF + invalid file rejection
    doc = pymupdf.open()
    pg = doc.new_page()
    pg.insert_text((50, 70), "REQ-PDF-01 Cart Checkout", fontsize=16, fontname="hebo")
    pg.insert_text((50, 100), "Users complete checkout and see order confirmation.", fontsize=11)
    pdf_bytes = doc.tobytes()
    doc.close()

    pdf_res = client.post(
        "/api/specs/import-pdf",
        files={"file": ("prd.pdf", pdf_bytes, "application/pdf")},
    )
    assert pdf_res.status_code == 200
    assert "REQ-PDF-01" in pdf_res.json()["detected_req_ids"]
    bad_pdf = client.post(
        "/api/specs/import-pdf",
        files={"file": ("bad.pdf", b"not-a-pdf", "application/pdf")},
    )
    assert bad_pdf.status_code == 400
    big_pdf = client.post(
        "/api/specs/import-pdf",
        files={"file": ("big.pdf", b"%PDF-1.7\n" + b"0" * (21 * 1024 * 1024), "application/pdf")},
    )
    assert big_pdf.status_code == 400
    assert "maximum allowed size" in big_pdf.json()["detail"]

    # Google OAuth status, auth-url, callback state validation, disconnect, upload
    assert client.get("/api/google/status").json()["configured"] is False
    assert client.get("/api/google/auth-url").status_code == 501

    monkeypatch.setattr(
        "app.main.build_oauth_url",
        lambda: ("https://accounts.google.com/o/oauth2/auth?state=teststate", "teststate"),
    )
    saved_tokens: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.main.complete_oauth_callback",
        lambda *, code, state, expected_state=None: saved_tokens.append((code, state)),
    )
    auth = client.get("/api/google/auth-url")
    assert auth.status_code == 200 and "url" in auth.json()

    bad_cb = client.get("/api/google/callback", params={"code": "c1", "state": "wrong"}, follow_redirects=False)
    assert bad_cb.status_code == 400
    good_cb = client.get("/api/google/callback", params={"code": "c1", "state": "teststate"}, follow_redirects=False)
    assert good_cb.status_code == 302
    assert good_cb.headers["location"] == "http://localhost:3000/#/settings?google=connected"
    assert saved_tokens == [("c1", "teststate")]

    monkeypatch.setattr("app.main.disconnect_google", lambda: None)
    assert client.post("/api/google/disconnect").json() == {"disconnected": True}

    # Create, generate, execute, then test regenerate + google sheets export
    rid = client.post(
        "/api/runs",
        json={"title": "Regen Run", "target_url": "http://localhost:5000", "pasted_spec": SPEC},
    ).json()["id"]
    assert client.post(f"/api/runs/{rid}/export/google-sheets", json={}).status_code == 501

    monkeypatch.setattr(
        "app.main.upload_xlsx_as_google_sheet",
        lambda xlsx_bytes, *, title: {
            "spreadsheet_id": "sheet_123",
            "url": "https://docs.google.com/spreadsheets/d/sheet_123/edit",
            "title": title,
        },
    )
    gs = client.post(f"/api/runs/{rid}/export/google-sheets", json={"project_name": "SwagLabs"})
    assert gs.status_code == 200 and gs.json()["spreadsheet_id"] == "sheet_123"

    client.post(f"/api/runs/{rid}/generate")
    ex = client.post(f"/api/runs/{rid}/execute", json={"concurrency": 1})
    assert ex.status_code == 200
    run_before = client.get(f"/api/runs/{rid}").json()
    assert run_before["signoff"] is not None
    assert len(run_before["executions"]) == 3

    target_case = run_before["test_cases"][0]
    other_ids_before = [c["id"] for c in run_before["test_cases"]]
    regen = client.post(
        f"/api/runs/{rid}/test-cases/{target_case['id']}/regenerate",
        json={"instruction": "Make assertion check exact header text."},
    )
    assert regen.status_code == 200
    run_after = regen.json()
    assert [c["id"] for c in run_after["test_cases"]] == other_ids_before
    assert run_after["test_cases"][0]["test_id"] == target_case["test_id"]
    assert run_after["test_cases"][0]["title"] == "Refined login verification"
    assert run_after["signoff"] is None
    assert {e["test_case_id"] for e in run_after["executions"]} == {
        run_before["test_cases"][1]["id"],
        run_before["test_cases"][2]["id"],
    }

    assert client.post(f"/api/runs/{rid}/test-cases/missing/regenerate", json={}).status_code == 404

    db = app.dependency_overrides[get_db]()
    asyncio.run(db.update_run_fields(rid, status="executing"))
    assert client.post(f"/api/runs/{rid}/test-cases/{target_case['id']}/regenerate", json={}).status_code == 409
    asyncio.run(db.update_run_fields(rid, status="planned"))

    # 422 when regenerated draft fails sanity checks after 1 retry
    class _BadDraftLLM:
        def with_structured_output(self, schema: Any, **_: Any) -> RunnableLambda:
            def _ans(_msgs: Any) -> Any:
                return CaseDraft(
                    test_id="TC-HP-01",
                    dimension="happy_path",
                    title="Bad case",
                    severity="high",
                    persona="standard_user",
                    navigation_goal="Click #login-button and verify.",
                    expected_observable_assertion="Works.",
                    source_req_ids=["REQ-LOGIN-01"],
                )

            async def _aans(msgs: Any) -> Any:
                return _ans(msgs)

            return RunnableLambda(_ans, afunc=_aans)

    app.dependency_overrides[get_llm_factory] = lambda: lambda *a, **k: _BadDraftLLM()
    bad_regen = client.post(
        f"/api/runs/{rid}/test-cases/{target_case['id']}/regenerate",
        json={"instruction": "Try again"},
    )
    assert bad_regen.status_code == 422


def test_demo_presets_endpoints_and_allowed_hosts(client: TestClient) -> None:
    presets_res = client.get("/api/presets")
    assert presets_res.status_code == 200
    presets_data = presets_res.json()
    assert {"saucedemo", "practicesoftwaretesting", "uitestingplayground"} <= set(presets_data)
    assert presets_data["uitestingplayground"]["url"].startswith("http://")

    pst = client.post(
        "/api/runs",
        json={
            "title": "Toolshop Demo",
            "preset": "practicesoftwaretesting",
            "extra_allowed_hosts": ["cdn.example.com"],
        },
    )
    assert pst.status_code == 201
    pst_run = pst.json()
    assert pst_run["target_url"] == "https://practicesoftwaretesting.com"
    assert "api.practicesoftwaretesting.com" in pst_run["extra_allowed_hosts"]
    assert "cdn.example.com" in pst_run["extra_allowed_hosts"]

    patched = client.patch(f"/api/runs/{pst_run['id']}", json={"preset": "uitestingplayground"})
    assert patched.status_code == 200
    uip_run = patched.json()
    assert uip_run["target_url"] == "http://uitestingplayground.com"
    assert "code.jquery.com" in uip_run["extra_allowed_hosts"]


async def test_site_memory_endpoints_list_and_clear(client: TestClient) -> None:
    db = app.dependency_overrides[get_db]() if get_db in app.dependency_overrides else None
    assert db is not None
    await db.upsert_site_memory("https://app-a.test", ["Add button is labeled Create"])
    await db.upsert_site_memory("https://app-b.test", ["Submit stays disabled until valid"])

    all_res = client.get("/api/site-memory")
    assert all_res.status_code == 200
    origins = {o["origin"]: o["notes"] for o in all_res.json()["origins"]}
    assert set(origins) == {"https://app-a.test", "https://app-b.test"}
    assert origins["https://app-a.test"][0]["note"] == "Add button is labeled Create"

    del_one = client.delete("/api/site-memory", params={"origin": "https://app-a.test"})
    assert del_one.status_code == 200 and del_one.json()["deleted"] == 1

    del_all = client.delete("/api/site-memory")
    assert del_all.status_code == 200 and del_all.json()["deleted"] == 1
    assert client.get("/api/site-memory").json() == {"origins": []}


