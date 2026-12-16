"""Offline FastAPI E2E integration tests for Phase 3 Deep API Logs & API Assertions."""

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


class FakeLLM:
    """Minimal structured-output stub for deterministic Sign-Off narrative generation."""

    def with_structured_output(self, schema: Any, **_: Any) -> RunnableLambda:
        def _answer(_msgs: Any) -> Any:
            if schema is SignoffNarrative:
                return SignoffNarrative(
                    executive_summary=[
                        "Executed UI scenarios with captured API logs and deterministic checks.",
                        "API assertions verified HTTP status codes and JSON payload fields.",
                        "Defects include failing API calls and redacted excerpts.",
                        "Review API verification results before release sign-off.",
                    ],
                    release_recommendation_note="Resolve failing API assertions before release.",
                )
            raise AssertionError(f"Unexpected schema: {schema}")

        async def _aanswer(msgs: Any) -> Any:
            return _answer(msgs)

        return RunnableLambda(_answer, afunc=_aanswer)


class FakeApiAgent:
    """Offline browser agent stub returning controllable api_logs and outcomes per test_id."""

    seen: ClassVar[list[BrowserRunRequest]] = []
    api_logs_by_test_id: ClassVar[dict[str, list[dict[str, Any]]]] = {}
    fail_test_ids: ClassVar[set[str]] = set()

    def __init__(self, artifacts_dir: Path, project_root: Path) -> None:
        self.artifacts_dir = artifacts_dir
        self.project_root = project_root

    async def stream_run(self, request: BrowserRunRequest) -> AsyncIterator[dict[str, Any]]:
        FakeApiAgent.seen.append(request)
        browser_run = f"run_{request.test_case_id}"
        shot = self.artifacts_dir / "runs" / browser_run / "step_01.webp"
        shot.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), "navy").save(shot, format="WEBP")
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
        failed = request.test_id in FakeApiAgent.fail_test_ids
        logs = list(FakeApiAgent.api_logs_by_test_id.get(request.test_id, []))
        result = BrowserRunResult(
            run_id=browser_run,
            test_case_id=request.test_case_id,
            test_id=request.test_id,
            worker_name=request.worker_name,
            persona=request.persona,
            outcome="bug_detected" if failed else "test_passed",
            steps_taken=1,
            max_steps=15,
            evidence_summary="UI banner error observed." if failed else "Order UI confirmed.",
            trajectory=[step],
            final_screenshot_path=shot_rel,
            api_logs=logs,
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
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY,
                status TEXT NOT NULL,
                total_amount REAL NOT NULL
            )
            """
        )
        conn.execute("INSERT INTO orders (id, status, total_amount) VALUES (1, 'PAID', 59.99)")
        conn.commit()
    finally:
        conn.close()
    return f"sqlite:///{db_path.as_posix()}"


def _create_run(client: TestClient, title: str = "API Checks SIT") -> dict[str, Any]:
    resp = client.post(
        "/api/runs",
        json={
            "title": title,
            "target_url": "http://localhost:5000",
            "pasted_spec": "## REQ-API-01 Order API\nCheckout posts a PAID order.\n",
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
    return _seed_target_sqlite(tmp_path / "target_orders.sqlite")


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    get_settings.cache_clear()
    db = SitDatabase(tmp_path / "bughive_phase3.sqlite")
    asyncio.run(db.init())
    artifacts = tmp_path / "artifacts"
    llm = FakeLLM()
    FakeApiAgent.seen = []
    FakeApiAgent.api_logs_by_test_id = {}
    FakeApiAgent.fail_test_ids = set()

    app.dependency_overrides = {
        get_db: lambda: db,
        get_retriever: lambda: FakeRetriever(),
        get_llm_factory: lambda: lambda *a, **k: llm,
        get_artifacts_dir: lambda: artifacts,
        get_agent_builder: lambda: lambda d: FakeApiAgent(d, tmp_path),
    }
    try:
        yield TestClient(app, base_url="http://localhost")
    finally:
        app.dependency_overrides = {}
        get_settings.cache_clear()


def test_put_test_cases_persists_and_validates_api_checks(client: TestClient) -> None:
    run = _create_run(client, "API Check Validation")
    rid = run["id"]

    # Reject missing expected_value when json_path is set with operator=equals -> 422
    bad_equals = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-API-BAD",
                    "title": "Missing expected value for equals",
                    "navigation_goal": "Submit checkout form on storefront.",
                    "expected_observable_assertion": "Confirmation screen is displayed.",
                    "api_checks": [
                        {
                            "label": "Order status PAID",
                            "method": "POST",
                            "path_pattern": "/api/orders",
                            "expected_status": 201,
                            "json_path": "data.status",
                            "operator": "equals",
                            "expected_value": None,
                        }
                    ],
                }
            ]
        },
    )
    assert bad_equals.status_code == 422

    # Reject missing expected_value when json_path is set with operator=contains -> 422
    bad_contains = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-API-BAD2",
                    "title": "Missing expected value for contains",
                    "navigation_goal": "Submit checkout form on storefront.",
                    "expected_observable_assertion": "Confirmation screen is displayed.",
                    "api_checks": [
                        {
                            "label": "Message contains added",
                            "method": "POST",
                            "path_pattern": "/api/cart",
                            "json_path": "message",
                            "operator": "contains",
                        }
                    ],
                }
            ]
        },
    )
    assert bad_contains.status_code == 422

    # Accept valid checks (auto-generates apic_ IDs, allows exists/not_null without expected_value)
    good = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-API-01",
                    "title": "Order API check persistence",
                    "navigation_goal": "Place order in storefront.",
                    "expected_observable_assertion": "Order confirmation appears.",
                    "api_checks": [
                        {
                            "label": "Order status PAID",
                            "method": "POST",
                            "path_pattern": "/api/orders",
                            "expected_status": 201,
                            "json_path": "data.status",
                            "operator": "equals",
                            "expected_value": "PAID",
                        },
                        {
                            "label": "Order ID not null",
                            "method": "POST",
                            "path_pattern": "/api/orders",
                            "expected_status": 201,
                            "json_path": "data.id",
                            "operator": "not_null",
                        },
                        {
                            "label": "Status only check",
                            "method": "GET",
                            "path_pattern": "/api/items",
                            "expected_status": 200,
                            "json_path": "   ",
                        },
                    ],
                }
            ]
        },
    )
    assert good.status_code == 200
    saved_tc = good.json()["test_cases"][0]
    assert len(saved_tc["api_checks"]) == 3
    assert all(chk["id"].startswith("apic_") for chk in saved_tc["api_checks"])
    assert saved_tc["api_checks"][2]["json_path"] is None

    # Verify persistence via GET /api/runs/{rid}
    reloaded = client.get(f"/api/runs/{rid}").json()
    assert reloaded["test_cases"][0]["api_checks"] == saved_tc["api_checks"]


def test_execute_ui_passing_api_checks_persists_logs_and_results(client: TestClient) -> None:
    run = _create_run(client, "API Pass Run")
    rid = run["id"]

    FakeApiAgent.api_logs_by_test_id["TC-API-PASS"] = [
        {
            "step_number": 1,
            "method": "POST",
            "path": "/api/orders",
            "status": 201,
            "ok": True,
            "duration_ms": 42.5,
            "resource_type": "fetch",
            "content_type": "application/json",
            "request_excerpt": '{"user":"alice","password":"[REDACTED]","item":"backpack"}',
            "response_excerpt": '{"data":{"id":"ORD-101","status":"PAID","total":59.99}}',
            "timestamp": "2026-12-15T10:00:00+00:00",
        },
        {
            "step_number": 2,
            "method": "GET",
            "path": "/api/items?token=[REDACTED]",
            "status": 200,
            "ok": True,
            "duration_ms": 18.0,
            "resource_type": "fetch",
            "content_type": "application/json",
            "request_excerpt": None,
            "response_excerpt": '{"items":[{"sku":"BP-1"}]}',
            "timestamp": "2026-12-15T10:00:01+00:00",
        },
    ]

    saved = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-API-PASS",
                    "title": "Checkout posts PAID order",
                    "severity": "high",
                    "navigation_goal": "Complete checkout on storefront.",
                    "expected_observable_assertion": "Order confirmation page appears.",
                    "source_req_ids": ["REQ-API-01"],
                    "api_checks": [
                        {
                            "label": "POST order returns PAID",
                            "method": "POST",
                            "path_pattern": "/api/orders",
                            "expected_status": 201,
                            "json_path": "data.status",
                            "operator": "equals",
                            "expected_value": "PAID",
                        },
                        {
                            "label": "Order ID populated",
                            "method": "POST",
                            "path_pattern": "/api/orders",
                            "expected_status": 201,
                            "json_path": "data.id",
                            "operator": "not_null",
                        },
                    ],
                }
            ]
        },
    )
    assert saved.status_code == 200

    res = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 1, "headless": True},
    )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    completed = [d for ev, d in events if ev == "browser.completed"]
    assert len(completed) == 1
    assert completed[0]["outcome"] == "test_passed"
    assert len(completed[0]["api_logs"]) == 2
    assert len(completed[0]["api_check_results"]) == 2
    assert all(r["passed"] is True for r in completed[0]["api_check_results"])
    assert "API checks passed (2/2)" in completed[0]["evidence_summary"]

    fetched = client.get(f"/api/runs/{rid}").json()
    ex = fetched["executions"][0]
    assert ex["outcome"] == "test_passed"
    assert len(ex["api_logs"]) == 2
    assert "[REDACTED]" in ex["api_logs"][0]["request_excerpt"]
    assert len(ex["api_check_results"]) == 2
    assert fetched["signoff"]["verdict"] == "GO"


def test_execute_ui_passes_but_api_check_fails_flips_to_bug_and_exports(
    client: TestClient,
) -> None:
    run = _create_run(client, "API Fail Export Run")
    rid = run["id"]

    FakeApiAgent.api_logs_by_test_id["TC-API-FAIL"] = [
        {
            "step_number": 1,
            "method": "GET",
            "path": "/api/items",
            "status": 200,
            "ok": True,
            "duration_ms": 14.2,
            "resource_type": "fetch",
            "content_type": "application/json",
            "request_excerpt": None,
            "response_excerpt": '{"items":[{"id":1}]}',
            "timestamp": "2026-12-15T10:00:00+00:00",
        },
        {
            "step_number": 2,
            "method": "POST",
            "path": "/api/orders",
            "status": 500,
            "ok": False,
            "duration_ms": 135.7,
            "resource_type": "fetch",
            "content_type": "application/json",
            "request_excerpt": '{"password":"[REDACTED]","total":59.99}',
            "response_excerpt": '{"error":"payment_gateway_timeout","status":"FAILED"}',
            "timestamp": "2026-12-15T10:00:01+00:00",
        },
    ]

    saved = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-API-FAIL",
                    "title": "Checkout API must return 201 PAID",
                    "severity": "high",
                    "navigation_goal": "Complete checkout on storefront.",
                    "expected_observable_assertion": "Order confirmation banner shown.",
                    "source_req_ids": ["REQ-API-01"],
                    "api_checks": [
                        {
                            "label": "Create order succeeds",
                            "method": "POST",
                            "path_pattern": "/api/orders",
                            "expected_status": 201,
                            "json_path": "status",
                            "operator": "equals",
                            "expected_value": "PAID",
                        }
                    ],
                }
            ]
        },
    )
    assert saved.status_code == 200

    res = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 1, "headless": True},
    )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    completed = [d for ev, d in events if ev == "browser.completed"]
    assert len(completed) == 1
    assert completed[0]["outcome"] == "bug_detected"
    assert "API check failed: Create order succeeds" in completed[0]["evidence_summary"]
    assert completed[0]["api_check_results"][0]["passed"] is False
    assert completed[0]["api_check_results"][0]["matched_status"] == 500

    fetched = client.get(f"/api/runs/{rid}").json()
    signoff = fetched["signoff"]
    assert signoff["verdict"] == "NO_GO"
    assert len(signoff["defects"]) == 1
    defect = signoff["defects"][0]
    assert defect["test_id"] == "TC-API-FAIL"
    assert len(defect["api_check_results"]) == 1
    assert defect["api_check_results"][0]["passed"] is False
    assert len(defect["api_errors"]) == 1
    assert defect["api_errors"][0]["status"] == 500

    # Sign-Off Markdown includes API assertions and failing 500 API call excerpt
    md = signoff["markdown_report"]
    assert "**API assertions:**" in md
    assert "[FAIL]" in md
    assert "Create order succeeds" in md
    assert "**Failing API calls (4xx/5xx):**" in md
    assert "POST /api/orders" in md
    assert "500" in md
    assert "payment_gateway_timeout" in md

    # Evidence DOCX includes API Assertions and API Logs tables
    ev_docx_resp = client.post(
        f"/api/runs/{rid}/export/evidence",
        json={"format": "docx", "screenshot_mode": "key"},
    )
    assert ev_docx_resp.status_code == 200
    docx_text = _extract_docx_text(ev_docx_resp.content)
    assert "API Assertions" in docx_text
    assert "Create order succeeds" in docx_text
    assert "FAIL" in docx_text
    assert "API Logs" in docx_text
    assert "/api/orders" in docx_text
    assert "payment_gateway_timeout" in docx_text

    # Evidence PDF renders cleanly with API tables
    ev_pdf_resp = client.post(
        f"/api/runs/{rid}/export/evidence",
        json={"format": "pdf", "screenshot_mode": "key"},
    )
    assert ev_pdf_resp.status_code == 200
    assert ev_pdf_resp.content.startswith(b"%PDF-")

    # Excel export keeps all 14 headers unchanged and includes API failure + 500 excerpt in notes
    xlsx_resp = client.post(f"/api/runs/{rid}/export/sheet", json={"format": "xlsx"})
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content))
    try:
        ws_script = wb["Test Script"]
        headers = [ws_script.cell(row=1, column=i).value for i in range(1, 15)]
        assert len(headers) == 14
        assert headers[0] == "TC ID"
        assert headers[11] == "Notes"
        assert headers[13] == "Feature Priority"

        script_cells = [
            str(cell.value or "")
            for row in ws_script.iter_rows()
            for cell in row
            if cell.value is not None
        ]
        assert any(
            "[API FAIL]" in txt
            and "Create order succeeds" in txt
            and "[API 500] POST /api/orders" in txt
            and "payment_gateway_timeout" in txt
            for txt in script_cells
        )

        ws_defects = wb["Defect List"]
        defect_cells = [
            str(cell.value or "")
            for row in ws_defects.iter_rows()
            for cell in row
            if cell.value is not None
        ]
        assert any(
            "API Assertions:" in txt
            and "[API FAIL]" in txt
            and "Failing API Calls:" in txt
            and "payment_gateway_timeout" in txt
            for txt in defect_cells
        )
    finally:
        wb.close()


def test_execute_combined_ui_db_and_api_checks_evaluates_both(
    client: TestClient,
    target_db_dsn: str,
) -> None:
    run = _create_run(client, "Combined UI+API+DB Run")
    rid = run["id"]

    FakeApiAgent.api_logs_by_test_id["TC-COMBO-01"] = [
        {
            "step_number": 1,
            "method": "POST",
            "path": "/api/orders",
            "status": 500,
            "ok": False,
            "duration_ms": 88.0,
            "resource_type": "fetch",
            "content_type": "application/json",
            "request_excerpt": '{"order":1}',
            "response_excerpt": '{"status":"ERROR"}',
            "timestamp": "2026-12-15T10:00:00+00:00",
        }
    ]

    saved = client.put(
        f"/api/runs/{rid}/test-cases",
        json={
            "test_cases": [
                {
                    "test_id": "TC-COMBO-01",
                    "title": "Checkout verifies API and DB together",
                    "severity": "high",
                    "navigation_goal": "Complete checkout in browser.",
                    "expected_observable_assertion": "Order confirmed in UI.",
                    "execution_mode": "ui_db",
                    "api_checks": [
                        {
                            "label": "Order API returns 201 PAID",
                            "method": "POST",
                            "path_pattern": "/api/orders",
                            "expected_status": 201,
                            "json_path": "status",
                            "operator": "equals",
                            "expected_value": "PAID",
                        }
                    ],
                    "db_checks": [
                        {
                            "label": "DB order status is PAID",
                            "query": "SELECT status FROM orders WHERE id = 1",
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

    # 1. API fails + DB passes -> BOTH evaluated, outcome stays bug_detected
    res = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 1, "headless": True, "db_dsn": target_db_dsn},
    )
    assert res.status_code == 200
    fetched = client.get(f"/api/runs/{rid}").json()
    ex = fetched["executions"][0]
    assert ex["outcome"] == "bug_detected"
    assert len(ex["api_check_results"]) == 1
    assert ex["api_check_results"][0]["passed"] is False
    assert len(ex["db_check_results"]) == 1
    assert ex["db_check_results"][0]["passed"] is True
    assert "API check failed" in ex["evidence_summary"]
    assert "DB checks passed (1/1)" in ex["evidence_summary"]

    # 2. API fails + missing DB DSN (connection_error) -> outcome stays bug_detected, DB error noted
    res_no_dsn = client.post(
        f"/api/runs/{rid}/execute",
        json={"concurrency": 1, "headless": True},
    )
    assert res_no_dsn.status_code == 200
    fetched2 = client.get(f"/api/runs/{rid}").json()
    ex2 = fetched2["executions"][0]
    assert ex2["outcome"] == "bug_detected"
    assert ex2["failure_reason"] is None
    assert ex2["api_check_results"][0]["passed"] is False
    assert "API check failed" in ex2["evidence_summary"]
    assert "database target" in ex2["evidence_summary"].lower()


def test_excel_import_preview_and_commit_with_api_check_column(client: TestClient) -> None:
    run = _create_run(client, "Excel API Import")
    rid = run["id"]

    xlsx_bytes = _build_import_xlsx(
        [
            "TC ID",
            "Title",
            "Test Steps",
            "Expected Result",
            "Severity",
            "API Check",
        ],
        [
            [
                "TC-API-IMP-1",
                "Checkout and catalog API checks",
                "Place order and refresh catalog",
                "Order confirmation appears",
                "High",
                "POST /api/orders 201 data.status=PAID; GET /api/items 200",
            ],
            [
                "TC-API-IMP-2",
                "Cart and checkout operators",
                "Add item and start checkout",
                "Checkout summary renders",
                "Medium",
                "POST /api/checkout 201 data.id not_null\nPOST /api/cart 200 message contains added",
            ],
            [
                "TC-API-IMP-3",
                "Malformed shorthand emits warning only",
                "Open dashboard page",
                "Dashboard renders normally",
                "Low",
                "unparseable text here; GET /api/profile 200 data.user exists",
            ],
        ],
    )

    preview_resp = client.post(
        f"/api/runs/{rid}/test-cases/import/preview-file",
        files={
            "file": (
                "api-cases.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert preview_resp.status_code == 200
    preview = preview_resp.json()
    assert preview["column_mapping"]["api_check"] == "API Check"
    assert preview["stats"]["valid_count"] == 3
    assert preview["stats"]["invalid_count"] == 0
    assert any("unparseable text here" in w for w in preview["warnings"])

    by_id = {c["test_id"]: c for c in preview["test_cases"]}
    checks1 = by_id["TC-API-IMP-1"]["api_checks"]
    assert len(checks1) == 2
    assert checks1[0]["method"] == "POST"
    assert checks1[0]["path_pattern"] == "/api/orders"
    assert checks1[0]["expected_status"] == 201
    assert checks1[0]["json_path"] == "data.status"
    assert checks1[0]["operator"] == "equals"
    assert checks1[0]["expected_value"] == "PAID"
    assert checks1[1]["method"] == "GET"
    assert checks1[1]["path_pattern"] == "/api/items"
    assert checks1[1]["expected_status"] == 200
    assert checks1[1]["json_path"] is None

    checks2 = by_id["TC-API-IMP-2"]["api_checks"]
    assert len(checks2) == 2
    assert checks2[0]["json_path"] == "data.id"
    assert checks2[0]["operator"] == "not_null"
    assert checks2[0]["expected_value"] is None
    assert checks2[1]["json_path"] == "message"
    assert checks2[1]["operator"] == "contains"
    assert checks2[1]["expected_value"] == "added"

    checks3 = by_id["TC-API-IMP-3"]["api_checks"]
    assert len(checks3) == 1
    assert checks3[0]["path_pattern"] == "/api/profile"
    assert checks3[0]["json_path"] == "data.user"
    assert checks3[0]["operator"] == "exists"

    # Commit imported cases and confirm api_checks persist on the run
    payload = [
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
            "api_checks": c["api_checks"],
        }
        for c in preview["test_cases"]
    ]
    commit_resp = client.post(
        f"/api/runs/{rid}/test-cases/import/commit",
        json={"mode": "replace", "test_cases": payload},
    )
    assert commit_resp.status_code == 200
    committed = {c["test_id"]: c for c in commit_resp.json()["test_cases"]}
    assert len(committed["TC-API-IMP-1"]["api_checks"]) == 2
    assert len(committed["TC-API-IMP-2"]["api_checks"]) == 2
    assert len(committed["TC-API-IMP-3"]["api_checks"]) == 1


def test_sit_database_idempotent_migration_adds_phase3_columns(tmp_path: Path) -> None:
    legacy_db = tmp_path / "legacy_phase2.sqlite"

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
                    spec_notes_json TEXT NOT NULL DEFAULT '[]',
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
                    review_note TEXT NOT NULL DEFAULT '',
                    execution_mode TEXT NOT NULL DEFAULT 'ui',
                    db_checks_json TEXT NOT NULL DEFAULT '[]'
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
                    deviation_notes_json TEXT NOT NULL DEFAULT '[]',
                    network_summary_json TEXT NOT NULL DEFAULT '[]',
                    blocker_action_needed TEXT,
                    db_check_results_json TEXT NOT NULL DEFAULT '[]',
                    started_at TEXT NOT NULL,
                    completed_at TEXT
                );
                INSERT INTO sit_runs (
                    id, title, target_url, model_pairing_json, created_at, updated_at
                ) VALUES (
                    'sit_legacy', 'Legacy Run', 'http://localhost:5000', '{}',
                    '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
                );
                INSERT INTO test_cases (
                    id, run_id, test_id, dimension, title
                ) VALUES (
                    'tc_legacy', 'sit_legacy', 'TC-LEG-01', 'happy_path', 'Legacy case'
                );
                INSERT INTO test_executions (
                    id, run_id, test_case_id, test_id, outcome, started_at
                ) VALUES (
                    'ex_legacy', 'sit_legacy', 'tc_legacy', 'TC-LEG-01',
                    'test_passed', '2026-01-01T00:00:00Z'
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
            assert "api_checks_json" in tc_cols
            assert {"api_logs_json", "api_check_results_json"} <= ex_cols

        run = await sit_db.get_run("sit_legacy")
        assert run is not None
        assert run["test_cases"][0]["api_checks"] == []
        assert run["executions"][0]["api_logs"] == []
        assert run["executions"][0]["api_check_results"] == []

    asyncio.run(_run_migration_check())
