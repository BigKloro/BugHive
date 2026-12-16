"""Offline FastAPI integration tests for Phase 2 read-only Database Verification."""

from __future__ import annotations

import asyncio
import io
import json
import sqlite3
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any, ClassVar

import aiosqlite
import pytest
from docx import Document
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from openpyxl import Workbook, load_workbook
from PIL import Image

from app.browser.schemas import BrowserRunRequest, BrowserRunResult, StepRecord
from app.core.config import get_settings
from app.core.db import SitDatabase
from app.main import (
    app,
    get_agent_builder,
    get_artifacts_dir,
    get_db,
    get_llm_factory,
    get_retriever,
)
from app.signoff.generator import SignoffNarrative

TRANSIENT_PW = "Sup3r-Secret-Login-Pw"
TOKEN_SECRET = "tok_live_secret_98765"
PG_PASSWORD = "pgSuperSecretPassword42"


class FakeLLM:
    """Minimal structured-output stub for Sign-Off narrative generation."""

    def with_structured_output(self, schema: Any, **_: Any) -> RunnableLambda:
        def _answer(_msgs: Any) -> Any:
            if schema is SignoffNarrative:
                return SignoffNarrative(
                    executive_summary=[
                        "Executed deterministic UI and read-only DB checks.",
                        "All DB assertions were evaluated against real query output.",
                        "Failed checks were logged as defects.",
                        "Review defect log before release.",
                    ],
                    release_recommendation_note="Resolve DB verification defects before release.",
                )
            raise AssertionError(f"Unexpected schema: {schema}")

        async def _aanswer(msgs: Any) -> Any:
            return _answer(msgs)

        return RunnableLambda(_answer, afunc=_aanswer)


class FakeAgent:
    """Offline browser agent stub recording all requests and returning controllable outcomes."""

    seen: ClassVar[list[BrowserRunRequest]] = []
    fail_test_ids: ClassVar[set[str]] = set()

    def __init__(self, artifacts_dir: Path, project_root: Path) -> None:
        self.artifacts_dir = artifacts_dir
        self.project_root = project_root

    async def stream_run(self, request: BrowserRunRequest) -> AsyncIterator[dict[str, Any]]:
        FakeAgent.seen.append(request)
        browser_run = f"run_{request.test_case_id}"
        shot = self.artifacts_dir / "runs" / browser_run / "step_01.webp"
        shot.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), "teal").save(shot, format="WEBP")
        shot_rel = shot.relative_to(self.project_root).as_posix()

        yield {
            "event": "browser.started",
            "data": {
                "run_id": browser_run,
                "test_case_id": request.test_case_id,
                "test_id": request.test_id,
                "worker_name": request.worker_name,
                "persona": request.persona,
                "start_url": request.start_url,
                "allowed_hosts": [],
                "max_steps": request.max_steps,
            },
        }
        await asyncio.sleep(0)
        step = StepRecord(
            step=1,
            url=request.start_url,
            action="finish",
            thought="Completed UI verification.",
            outcome="in_progress",
            screenshot_path=shot_rel,
        )
        yield {
            "event": "browser.step_completed",
            "data": {"run_id": browser_run, **step.model_dump()},
        }
        failed = request.test_id in FakeAgent.fail_test_ids
        result = BrowserRunResult(
            run_id=browser_run,
            test_case_id=request.test_case_id,
            test_id=request.test_id,
            worker_name=request.worker_name,
            persona=request.persona,
            outcome="bug_detected" if failed else "test_passed",
            steps_taken=1,
            max_steps=15,
            evidence_summary="UI checkout error banner shown." if failed else "Order UI confirmed.",
            trajectory=[step],
            final_screenshot_path=shot_rel,
        )
        yield {"event": "browser.completed", "data": result.model_dump(mode="json")}


class FakeRetriever:
    def collection_points_count(self) -> int:
        return 0


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.strip().split("\n\n"):
        if not block.strip():
            continue
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def _seed_target_sqlite(db_path: Path) -> str:
    """Create a synthetic SQLite target database with orders & sensitive column."""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY,
                customer_email TEXT NOT NULL,
                status TEXT NOT NULL,
                total_amount REAL NOT NULL,
                secret_token TEXT NOT NULL,
                notes TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO orders (id, customer_email, status, total_amount, secret_token, notes)
            VALUES (1, 'alice@example.test', 'PAID', 49.99, ?, ?)
            """,
            (TOKEN_SECRET, f"ref={TRANSIENT_PW}"),
        )
        conn.commit()
    finally:
        conn.close()
    return f"sqlite:///{db_path.as_posix()}"


def _create_run(client: TestClient, title: str = "DB Verification SIT") -> dict[str, Any]:
    resp = client.post(
        "/api/runs",
        json={
            "title": title,
            "target_url": "http://localhost:5000",
            "pasted_spec": "## REQ-ORD-01 Orders\nCompleted checkout persists a PAID order.\n",
        },
    )
    assert resp.status_code == 201
    return resp.json()


def _extract_docx_text(raw_bytes: bytes) -> str:
    doc = Document(io.BytesIO(raw_bytes))
    parts: list[str] = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def _build_import_xlsx(headers: list[str], rows: list[list[Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Test Script"
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def target_db_dsn(tmp_path: Path) -> str:
    return _seed_target_sqlite(tmp_path / "target_app.sqlite")


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    for key in list(__import__("os").environ):
        if key.startswith("DB_PROFILE_") and key.endswith("_URL"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv("DB_PROFILES_JSON", raising=False)
    get_settings.cache_clear()

    db = SitDatabase(tmp_path / "bughive_sit.sqlite")
    asyncio.run(db.init())
    artifacts = tmp_path / "artifacts"
    llm = FakeLLM()
    FakeAgent.seen = []
    FakeAgent.fail_test_ids = set()

    app.dependency_overrides = {
        get_db: lambda: db,
        get_retriever: lambda: FakeRetriever(),
        get_llm_factory: lambda: lambda *a, **k: llm,
        get_artifacts_dir: lambda: artifacts,
        get_agent_builder: lambda: lambda d: FakeAgent(d, tmp_path),
    }
    try:
        yield TestClient(app, base_url="http://localhost")
    finally:
        app.dependency_overrides = {}
        get_settings.cache_clear()


def test_health_and_db_profiles_are_masked(
    client: TestClient,
    target_db_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pg_dsn = (
        f"postgresql://readonly_user:{PG_PASSWORD}"
        "@db.staging.internal:5432/orders_db?sslmode=require"
    )
    monkeypatch.setenv("DB_PROFILE_DEMO_SQLITE_URL", target_db_dsn)
    monkeypatch.setenv("DB_PROFILE_STAGING_PG_URL", pg_dsn)
    get_settings.cache_clear()

    health = client.get("/health")
    assert health.status_code == 200
    health_body = health.json()
    assert "db_profiles" in health_body
    names = [p["name"] for p in health_body["db_profiles"]]
    assert names == ["demo_sqlite", "staging_pg"]

    profiles_resp = client.get("/api/db/profiles")
    assert profiles_resp.status_code == 200
    profiles = profiles_resp.json()["profiles"]
    assert profiles == health_body["db_profiles"]

    by_name = {p["name"]: p for p in profiles}
    assert by_name["demo_sqlite"]["engine"] == "sqlite"
    assert by_name["staging_pg"]["engine"] == "postgresql"
    assert PG_PASSWORD not in json.dumps(profiles)
    assert "sslmode=require" not in by_name["staging_pg"]["masked_target"]
    assert "db.staging.internal:5432/orders_db" in by_name["staging_pg"]["masked_target"]


def test_db_test_connection_profiles_dsn_and_errors(
    client: TestClient,
    target_db_dsn: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DB_PROFILE_LOCAL_DEMO_URL", target_db_dsn)
    get_settings.cache_clear()

    # Neither profile nor DSN -> 400
    r_empty = client.post("/api/db/test-connection", json={})
    assert r_empty.status_code == 400

    # Unknown profile -> 400
    r_unknown = client.post("/api/db/test-connection", json={"db_profile": "does_not_exist"})
    assert r_unknown.status_code == 400
    assert "Unknown database profile" in r_unknown.json()["detail"]

    # Named profile -> ok=True
    r_profile = client.post("/api/db/test-connection", json={"db_profile": "local_demo"})
    assert r_profile.status_code == 200
    p_data = r_profile.json()
    assert p_data["ok"] is True
    assert p_data["engine"] == "sqlite"
    assert p_data["latency_ms"] >= 0

    # Transient DSN takes precedence over unknown profile -> ok=True
    r_dsn = client.post(
        "/api/db/test-connection",
        json={"db_profile": "ignored_unknown", "db_dsn": target_db_dsn},
    )
    assert r_dsn.status_code == 200
    assert r_dsn.json()["ok"] is True
    assert r_dsn.json()["engine"] == "sqlite"

    # Missing SQLite file -> HTTP 200 with ok=False
    missing_dsn = f"sqlite:///{(tmp_path / 'missing_target.sqlite').as_posix()}"
    r_missing = client.post("/api/db/test-connection", json={"db_dsn": missing_dsn})
    assert r_missing.status_code == 200
    m_data = r_missing.json()
    assert m_data["ok"] is False
    assert m_data["engine"] == "sqlite"


def test_put_test_cases_validates_sql_and_execution_modes(client: TestClient) -> None:
    run = _create_run(client)
    rid = run["id"]

    # Reject unsafe mutating SQL -> 422
    bad_sql = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-DB-BAD",
                    "title": "Unsafe delete check",
                    "execution_mode": "db_only",
                    "db_checks": [
                        {
                            "label": "Mutate orders",
                            "query": "DELETE FROM orders WHERE id = 1",
                            "assertion_type": "row_count",
                            "operator": ">=",
                            "expected": "1",
                        }
                    ],
                }
            ]
        },
    )
    assert bad_sql.status_code == 422

    # Reject ui_db with 0 DB checks -> 422
    missing_checks = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-UIDB-EMPTY",
                    "title": "UI+DB missing checks",
                    "navigation_goal": "Complete checkout on storefront.",
                    "expected_observable_assertion": "Order confirmation page appears.",
                    "execution_mode": "ui_db",
                    "db_checks": [],
                }
            ]
        },
    )
    assert missing_checks.status_code == 422

    # Accept valid ui_db AND db_only (db_only needs no navigation_goal/expected)
    valid = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-UIDB-01",
                    "title": "Checkout persists order",
                    "severity": "high",
                    "navigation_goal": "Submit checkout form for alice@example.test.",
                    "expected_observable_assertion": "Order confirmation banner is displayed.",
                    "execution_mode": "ui_db",
                    "db_checks": [
                        {
                            "label": "Order marked PAID",
                            "query": "SELECT status FROM orders WHERE id = 1;",
                            "assertion_type": "field_equals",
                            "column": "status",
                            "operator": "==",
                            "expected": "PAID",
                        }
                    ],
                },
                {
                    "test_id": "TC-DBONLY-01",
                    "title": "Verify seeded order exists",
                    "severity": "medium",
                    "execution_mode": "db_only",
                    "db_checks": [
                        {
                            "label": "At least one PAID order",
                            "query": "SELECT id, status FROM orders WHERE status = 'PAID'",
                            "assertion_type": "row_count",
                            "operator": ">=",
                            "expected": "1",
                        }
                    ],
                },
            ]
        },
    )
    assert valid.status_code == 200
    saved = valid.json()["test_cases"]
    assert [tc["execution_mode"] for tc in saved] == ["ui_db", "db_only"]
    assert saved[0]["db_checks"][0]["id"].startswith("dbc_")
    # Trailing semicolon normalized by validate_readonly_sql
    assert not saved[0]["db_checks"][0]["query"].endswith(";")
    assert saved[1]["navigation_goal"] == ""
    assert saved[1]["db_checks"][0]["id"].startswith("dbc_")


def test_execute_ui_db_pass_persists_db_results_and_redacts_secrets(
    client: TestClient,
    target_db_dsn: str,
) -> None:
    run = _create_run(client, "UI+DB Pass Run")
    rid = run["id"]

    saved = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-UIDB-PASS",
                    "title": "Checkout creates PAID order for logged-in customer",
                    "severity": "high",
                    "persona": "customer",
                    "navigation_goal": "Complete checkout as customer.",
                    "expected_observable_assertion": "Order confirmation screen renders.",
                    "source_req_ids": ["REQ-ORD-01"],
                    "execution_mode": "ui_db",
                    "db_checks": [
                        {
                            "label": "Order row paid for login user",
                            "query": (
                                "SELECT customer_email, status, secret_token, notes "
                                "FROM orders WHERE customer_email = :login_username"
                            ),
                            "assertion_type": "field_equals",
                            "column": "status",
                            "operator": "==",
                            "expected": "PAID",
                        }
                    ],
                }
            ]
        },
    )
    assert saved.status_code == 200

    res = client.post(
        f"/api/runs/{rid}/execute",
        json={
            "concurrency": 1,
            "headless": True,
            "login_username": "alice@example.test",
            "login_password": TRANSIENT_PW,
            "db_dsn": target_db_dsn,
        },
    )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    completed = [d for ev, d in events if ev == "browser.completed"]
    assert len(completed) == 1
    assert completed[0]["outcome"] == "test_passed"
    assert len(completed[0]["db_check_results"]) == 1
    assert completed[0]["db_check_results"][0]["passed"] is True
    assert "DB checks passed (1/1)" in completed[0]["evidence_summary"]

    # Secrets & sensitive columns must NEVER leak in SSE or persisted state
    assert TOKEN_SECRET not in res.text
    assert TRANSIENT_PW not in res.text
    assert target_db_dsn not in res.text

    fetched = client.get(f"/api/runs/{rid}").json()
    assert len(FakeAgent.seen) == 1
    ex = fetched["executions"][0]
    assert ex["outcome"] == "test_passed"
    sample_row = ex["db_check_results"][0]["sample_rows"][0]
    assert sample_row["secret_token"] == "[REDACTED]"
    assert sample_row["notes"] == "ref=[REDACTED]"
    assert fetched["signoff"]["verdict"] == "GO"


def test_execute_ui_db_fail_flips_to_bug_detected_and_propagates_to_exports(
    client: TestClient,
    target_db_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DB_PROFILE_TARGET_SQLITE_URL", target_db_dsn)
    get_settings.cache_clear()

    run = _create_run(client, "UI+DB Fail Run")
    rid = run["id"]

    saved = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-UIDB-FAIL",
                    "title": "Cancelled order updates DB status",
                    "severity": "high",
                    "navigation_goal": "Click cancel order on order #1.",
                    "expected_observable_assertion": "Order shows cancelled banner in UI.",
                    "source_req_ids": ["REQ-ORD-01"],
                    "execution_mode": "ui_db",
                    "db_checks": [
                        {
                            "label": "Order status updated to CANCELLED",
                            "query": "SELECT id, status, secret_token FROM orders WHERE id = 1",
                            "assertion_type": "field_equals",
                            "column": "status",
                            "operator": "==",
                            "expected": "CANCELLED",
                        }
                    ],
                }
            ]
        },
    )
    assert saved.status_code == 200

    res = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 1, "headless": True, "db_profile": "target_sqlite"},
    )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    completed = [d for ev, d in events if ev == "browser.completed"]
    assert len(completed) == 1
    assert completed[0]["outcome"] == "bug_detected"
    assert "DB check failed: Order status updated to CANCELLED" in completed[0]["evidence_summary"]
    assert completed[0]["db_check_results"][0]["passed"] is False

    fetched = client.get(f"/api/runs/{rid}").json()
    signoff = fetched["signoff"]
    assert signoff["verdict"] == "NO_GO"
    assert len(signoff["defects"]) == 1
    defect = signoff["defects"][0]
    assert defect["test_id"] == "TC-UIDB-FAIL"
    assert len(defect["db_check_results"]) == 1
    assert defect["db_check_results"][0]["passed"] is False

    # Sign-Off Markdown includes DB check failure details
    md = signoff["markdown_report"]
    assert "**Database checks:**" in md
    assert "[FAIL]" in md
    assert "Order status updated to CANCELLED" in md
    assert TOKEN_SECRET not in md

    # Evidence DOCX includes Database Verification table with failure & redacted sample
    ev_resp = client.post(
        f"/api/runs/{rid}/export/evidence",
        json={"format": "docx", "screenshot_mode": "key"},
    )
    assert ev_resp.status_code == 200
    docx_text = _extract_docx_text(ev_resp.content)
    assert "Database Verification" in docx_text
    assert "Order status updated to CANCELLED" in docx_text
    assert "FAIL" in docx_text
    assert "[REDACTED]" in docx_text
    assert TOKEN_SECRET not in docx_text

    # Excel export preserves headers and includes [DB FAIL] in Notes & Defect List
    xlsx_resp = client.post(f"/api/runs/{rid}/export/sheet", json={"format": "xlsx"})
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content))
    try:
        ws_script = wb["Test Script"]
        script_cells = [
            str(cell.value or "")
            for row in ws_script.iter_rows()
            for cell in row
            if cell.value is not None
        ]
        assert any(
            "[DB FAIL]" in txt and "Order status updated to CANCELLED" in txt
            for txt in script_cells
        )

        ws_defects = wb["Defect List"]
        defect_cells = [
            str(cell.value or "")
            for row in ws_defects.iter_rows()
            for cell in row
            if cell.value is not None
        ]
        assert any("Database Checks:" in txt and "[DB FAIL]" in txt for txt in defect_cells)
    finally:
        wb.close()


def test_execute_ui_db_skips_db_checks_when_ui_fails(
    client: TestClient,
    target_db_dsn: str,
) -> None:
    run = _create_run(client, "UI Fail Skips DB")
    rid = run["id"]
    FakeAgent.fail_test_ids = {"TC-UIFAIL-01"}

    saved = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-UIFAIL-01",
                    "title": "Checkout fails in UI",
                    "navigation_goal": "Complete checkout in browser.",
                    "expected_observable_assertion": "Order confirmed.",
                    "execution_mode": "ui_db",
                    "db_checks": [
                        {
                            "label": "Should not run after UI failure",
                            "query": "SELECT id FROM orders",
                            "assertion_type": "row_count",
                            "operator": ">=",
                            "expected": "1",
                        }
                    ],
                }
            ]
        },
    )
    assert saved.status_code == 200

    res = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 1, "headless": True, "db_dsn": target_db_dsn},
    )
    assert res.status_code == 200
    fetched = client.get(f"/api/runs/{rid}").json()
    ex = fetched["executions"][0]
    assert ex["outcome"] == "bug_detected"
    assert ex["db_check_results"] == []


def test_execute_db_only_skips_browser_and_handles_pass_fail_and_missing_dsn(
    client: TestClient,
    target_db_dsn: str,
) -> None:
    run = _create_run(client, "DB-Only Suite")
    rid = run["id"]

    saved = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-DB-PASS",
                    "title": "Order total equals 49.99",
                    "severity": "medium",
                    "execution_mode": "db_only",
                    "db_checks": [
                        {
                            "label": "Total amount is 49.99",
                            "query": "SELECT total_amount FROM orders WHERE id = 1",
                            "assertion_type": "field_equals",
                            "column": "total_amount",
                            "operator": "==",
                            "expected": "49.99",
                        }
                    ],
                },
                {
                    "test_id": "TC-DB-FAIL",
                    "title": "No PAID orders should exist (intentional fail)",
                    "severity": "high",
                    "execution_mode": "db_only",
                    "db_checks": [
                        {
                            "label": "Zero paid orders",
                            "query": "SELECT id FROM orders WHERE status = 'PAID'",
                            "assertion_type": "no_rows",
                            "operator": "==",
                            "expected": "0",
                        }
                    ],
                },
            ]
        },
    )
    assert saved.status_code == 200

    # 1. Execute with valid DSN -> browser NEVER invoked; 1 pass + 1 bug_detected
    res = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 2, "headless": True, "db_dsn": target_db_dsn},
    )
    assert res.status_code == 200
    assert FakeAgent.seen == []

    events = _parse_sse(res.text)
    agent_events = [
        d for ev, d in events if ev == "swarm.agent_status" and d["agent"] == "db-verifier-1"
    ]
    assert any(d["status"] == "working" for d in agent_events)
    assert any(d["status"] == "done" for d in agent_events)

    started_events = [d for ev, d in events if ev == "browser.started"]
    assert len(started_events) == 2
    assert all(d["worker_name"] == "db-verifier-1" and d["max_steps"] == 1 for d in started_events)

    completed_by_tid = {d["test_id"]: d for ev, d in events if ev == "browser.completed"}
    assert completed_by_tid["TC-DB-PASS"]["outcome"] == "test_passed"
    assert completed_by_tid["TC-DB-PASS"]["steps_taken"] == 0
    assert completed_by_tid["TC-DB-PASS"]["trajectory"] == []
    assert completed_by_tid["TC-DB-FAIL"]["outcome"] == "bug_detected"

    fetched = client.get(f"/api/runs/{rid}").json()
    assert fetched["signoff"]["verdict"] == "NO_GO"

    # 2. Execute without any DB profile or DSN -> agent_blocked (db_connection_error)
    res_no_dsn = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 1, "headless": True},
    )
    assert res_no_dsn.status_code == 200
    assert FakeAgent.seen == []
    blocked_events = [d for ev, d in _parse_sse(res_no_dsn.text) if ev == "browser.completed"]
    assert len(blocked_events) == 2
    for ev_data in blocked_events:
        assert ev_data["outcome"] == "agent_blocked"
        assert ev_data["failure_reason"] == "db_connection_error"
        assert ev_data["blocker_action_needed"]
        assert ev_data["db_check_results"] == []

    # 3. Execute with unknown named DB profile -> agent_blocked with profile error message
    res_bad_profile = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 1, "headless": True, "db_profile": "missing_profile"},
    )
    assert res_bad_profile.status_code == 200
    assert FakeAgent.seen == []
    bad_prof_events = [d for ev, d in _parse_sse(res_bad_profile.text) if ev == "browser.completed"]
    assert len(bad_prof_events) == 2
    assert all(
        ev_data["outcome"] == "agent_blocked"
        and ev_data["failure_reason"] == "db_connection_error"
        and "missing_profile" in (ev_data["blocker_action_needed"] or "")
        for ev_data in bad_prof_events
    )


def test_excel_import_preview_and_commit_with_db_columns(
    client: TestClient,
    target_db_dsn: str,
) -> None:
    run = _create_run(client, "Excel DB Import")
    rid = run["id"]

    xlsx_bytes = _build_import_xlsx(
        [
            "TC ID",
            "Title",
            "Test Steps",
            "Expected Result",
            "Severity",
            "Execution Mode",
            "DB Query",
            "DB Expected",
        ],
        [
            [
                "TC-IMP-UIDB",
                "Checkout writes PAID order",
                "Complete checkout for alice@example.test",
                "Order confirmation page is shown",
                "High",
                "ui_db",
                "SELECT status FROM orders WHERE id = 1",
                "status=PAID",
            ],
            [
                "TC-IMP-DBONLY",
                "Verify orders table has rows",
                "",
                "",
                "Medium",
                "db_only",
                "SELECT id, total_amount FROM orders",
                ">= 1",
            ],
            [
                "TC-IMP-UNSAFE",
                "Dangerous drop table query",
                "",
                "",
                "High",
                "db_only",
                "DROP TABLE orders",
                ">= 1",
            ],
        ],
    )

    preview_resp = client.post(
        f"/api/runs/{rid}/test-cases/import/preview-file",
        files={
            "file": (
                "db-cases.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert preview_resp.status_code == 200
    preview = preview_resp.json()
    assert preview["column_mapping"]["execution_mode"] == "Execution Mode"
    assert preview["column_mapping"]["db_query"] == "DB Query"
    assert preview["column_mapping"]["db_expected"] == "DB Expected"
    assert preview["stats"]["valid_count"] == 2
    assert preview["stats"]["invalid_count"] == 1

    cases_by_id = {c["test_id"]: c for c in preview["test_cases"]}
    assert cases_by_id["TC-IMP-UIDB"]["valid"] is True
    assert cases_by_id["TC-IMP-UIDB"]["execution_mode"] == "ui_db"
    assert cases_by_id["TC-IMP-UIDB"]["db_checks"][0]["assertion_type"] == "field_equals"
    assert cases_by_id["TC-IMP-UIDB"]["db_checks"][0]["column"] == "status"
    assert cases_by_id["TC-IMP-UIDB"]["db_checks"][0]["expected"] == "PAID"

    assert cases_by_id["TC-IMP-DBONLY"]["valid"] is True
    assert cases_by_id["TC-IMP-DBONLY"]["execution_mode"] == "db_only"
    assert cases_by_id["TC-IMP-DBONLY"]["db_checks"][0]["assertion_type"] == "row_count"
    assert cases_by_id["TC-IMP-DBONLY"]["db_checks"][0]["operator"] == ">="
    assert cases_by_id["TC-IMP-DBONLY"]["db_checks"][0]["expected"] == "1"

    assert cases_by_id["TC-IMP-UNSAFE"]["valid"] is False
    assert cases_by_id["TC-IMP-UNSAFE"]["approved"] is False
    assert any("Unsafe" in issue for issue in cases_by_id["TC-IMP-UNSAFE"]["issues"])

    # Commit the 2 valid rows and confirm execution_mode + db_checks persist & execute
    valid_payload = [
        {
            "test_id": c["test_id"],
            "dimension": c["dimension"],
            "title": c["title"],
            "severity": c["severity"],
            "persona": c["persona"],
            "preconditions": c["preconditions"],
            "navigation_goal": c["navigation_goal"],
            "expected_observable_assertion": c["expected_observable_assertion"],
            "source_req_ids": c["source_req_ids"],
            "approved": True,
            "review_note": c["review_note"],
            "execution_mode": c["execution_mode"],
            "db_checks": c["db_checks"],
        }
        for c in preview["test_cases"]
        if c["valid"]
    ]
    commit_resp = client.post(
        f"/api/runs/{rid}/test-cases/import/commit",
        json={"mode": "replace", "test_cases": valid_payload},
    )
    assert commit_resp.status_code == 200
    committed = commit_resp.json()["test_cases"]
    assert [(c["test_id"], c["execution_mode"]) for c in committed] == [
        ("TC-IMP-UIDB", "ui_db"),
        ("TC-IMP-DBONLY", "db_only"),
    ]
    assert len(committed[0]["db_checks"]) == 1
    assert len(committed[1]["db_checks"]) == 1

    exec_resp = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 1, "headless": True, "db_dsn": target_db_dsn},
    )
    assert exec_resp.status_code == 200
    # Only the ui_db case should invoke FakeAgent; db_only runs without browser
    assert [r.test_id for r in FakeAgent.seen] == ["TC-IMP-UIDB"]
    final_run = client.get(f"/api/runs/{rid}").json()
    assert {e["test_id"]: e["outcome"] for e in final_run["executions"]} == {
        "TC-IMP-UIDB": "test_passed",
        "TC-IMP-DBONLY": "test_passed",
    }
    assert final_run["signoff"]["verdict"] == "GO"


def test_sit_database_idempotent_migration_adds_phase2_columns(tmp_path: Path) -> None:
    legacy_db = tmp_path / "legacy.sqlite"

    async def _run_migration_check() -> None:
        async with aiosqlite.connect(legacy_db) as conn:
            await conn.executescript(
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
                );
                CREATE TABLE test_cases (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    test_id TEXT NOT NULL,
                    dimension TEXT NOT NULL,
                    title TEXT NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'high',
                    persona TEXT NOT NULL DEFAULT 'standard_user',
                    preconditions TEXT NOT NULL DEFAULT '',
                    navigation_goal TEXT NOT NULL DEFAULT '',
                    expected_observable_assertion TEXT NOT NULL DEFAULT '',
                    source_req_ids_json TEXT NOT NULL DEFAULT '[]',
                    approved INTEGER NOT NULL DEFAULT 1,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    review_note TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE test_executions (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    test_case_id TEXT NOT NULL,
                    test_id TEXT NOT NULL,
                    worker_name TEXT NOT NULL DEFAULT 'browser-runner-1',
                    outcome TEXT NOT NULL DEFAULT 'pending',
                    failure_reason TEXT,
                    steps_taken INTEGER NOT NULL DEFAULT 0,
                    max_steps INTEGER NOT NULL DEFAULT 15,
                    duration_ms REAL NOT NULL DEFAULT 0.0,
                    evidence_summary TEXT NOT NULL DEFAULT '',
                    console_errors_json TEXT NOT NULL DEFAULT '[]',
                    trajectory_json TEXT NOT NULL DEFAULT '[]',
                    final_screenshot_path TEXT,
                    started_at TEXT NOT NULL,
                    completed_at TEXT
                );
                """
            )
            await conn.commit()

        sit_db = SitDatabase(legacy_db)
        await sit_db.init()
        # Second init must stay idempotent
        await sit_db.init()

        async with aiosqlite.connect(legacy_db) as conn:
            tc_cols = {
                row[1]
                for row in await (await conn.execute("PRAGMA table_info(test_cases);")).fetchall()
            }
            ex_cols = {
                row[1]
                for row in await (
                    await conn.execute("PRAGMA table_info(test_executions);")
                ).fetchall()
            }
            assert {"execution_mode", "db_checks_json"} <= tc_cols
            assert "db_check_results_json" in ex_cols

    asyncio.run(_run_migration_check())
