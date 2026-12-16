"""Tests for Phase 1 selective execution, AI flow analysis, scale import, and read-only guard."""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pydantic import BaseModel

from app.agents.flow_analyzer import (
    _LLMCaseTriage,
    _LLMChunkFlowResponse,
    _LLMFlowDraft,
    _LLMMergeFlowDraft,
    _LLMMergeResponse,
    analyze_test_flows,
    estimate_flow_analysis,
)
from app.browser.agent import is_readonly_request_allowed
from app.browser.schemas import BrowserRunRequest, BrowserRunResult
from app.core.db import SitDatabase
from app.main import _FLOW_ANALYSIS_RUNS, app, get_agent_builder, get_db, get_llm_factory
from app.signoff.import_sheet import MAX_PARSED_CASES, parse_spreadsheet


class _FakeStructured:
    def __init__(self, schema: type[BaseModel], resolver: Any) -> None:
        self._schema = schema
        self._resolver = resolver

    async def ainvoke(self, messages: list[Any]) -> Any:
        return self._resolver(self._schema, messages)

    def invoke(self, messages: list[Any]) -> Any:
        return self._resolver(self._schema, messages)


class _FakeLLM:
    def __init__(self, resolver: Any) -> None:
        self._resolver = resolver

    def with_structured_output(self, schema: type[BaseModel]) -> _FakeStructured:
        return _FakeStructured(schema, self._resolver)


def _make_xlsx_bytes(rows: list[list[str]], *, rtm_rows: list[list[str]] | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Test Script"
    for r in rows:
        ws.append(r)
    if rtm_rows:
        ws_rtm = wb.create_sheet("RTM")
        for _ in range(26):
            ws_rtm.append([])
        for r in rtm_rows:
            ws_rtm.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_import_parses_over_200_cases_and_preserves_category_and_status() -> None:
    assert MAX_PARSED_CASES >= 1000
    header = [
        "TC ID",
        "Title / Description",
        "Pos/Neg",
        "Priority",
        "Type",
        "Precondition",
        "Test Steps",
        "Expected Result",
        "Status",
        "Reference",
    ]
    rows = [header]
    for i in range(1, 255):
        rows.append(
            [
                f"MOD-01-{i:03d}",
                f"Verify synthetic scenario {i}",
                "Negative" if i % 3 == 0 else "Positive",
                "High",
                "Security" if i % 5 == 0 else "Functional",
                "User is on the app",
                f"Perform synthetic UI step {i}",
                f"Expected synthetic UI state {i}",
                "Passed" if i <= 10 else "Not Tested",
                "MOD-01",
            ]
        )

    res = parse_spreadsheet(_make_xlsx_bytes(rows), filename="large_suite.xlsx")
    assert len(res.test_cases) == 254
    assert not any("capped" in w.lower() for w in res.warnings)
    assert res.test_cases[0].category == "Functional"
    assert res.test_cases[0].imported_status == "Passed"
    assert res.test_cases[4].category == "Security"
    assert res.test_cases[4].dimension == "negative_auth"
    assert res.test_cases[12].imported_status == "Not Tested"


def test_import_deduplicates_story_aliases_from_rtm_and_divider() -> None:
    rows = [
        [
            "TC ID",
            "Title / Description",
            "Pos/Neg",
            "Priority",
            "Type",
            "Test Steps",
            "Expected Result",
            "Status",
            "Reference",
        ],
        ["-- PROJ-101: US-AUTH-01 User Sign In --"],
        [
            "AUTH-01-01",
            "Sign in with valid credentials",
            "Positive",
            "High",
            "Integration",
            "Open login page and sign in",
            "Dashboard loads cleanly",
            "Not Tested",
            "PRD v2 - US-AUTH-01 Scenario 1",
        ],
    ]
    rtm_rows = [
        ["AUTH-01", "PROJ-101 US-AUTH-01 - User Sign In"],
    ]
    res = parse_spreadsheet(
        _make_xlsx_bytes(rows, rtm_rows=rtm_rows),
        filename="aliased_stories.xlsx",
    )
    assert len(res.test_cases) == 1
    assert res.test_cases[0].source_req_ids == ["AUTH-01"]
    assert res.test_cases[0].category == "Integration"
    assert [r.req_id for r in res.requirements] == ["AUTH-01"]


def test_readonly_request_filter() -> None:
    assert is_readonly_request_allowed("GET", "https://staging.example.test/api/orders") is True
    assert is_readonly_request_allowed("HEAD", "https://staging.example.test/api/orders") is True
    assert is_readonly_request_allowed("OPTIONS", "https://staging.example.test/api/orders") is True
    assert is_readonly_request_allowed("POST", "https://staging.example.test/api/auth/login") is True
    assert is_readonly_request_allowed("POST", "https://staging.example.test/oauth/token") is True
    assert is_readonly_request_allowed("POST", "https://staging.example.test/api/orders") is False
    assert is_readonly_request_allowed("PUT", "https://staging.example.test/api/orders/12") is False
    assert is_readonly_request_allowed("PATCH", "https://staging.example.test/api/orders/12") is False
    assert is_readonly_request_allowed("DELETE", "https://staging.example.test/api/orders/12") is False


@pytest.mark.asyncio
async def test_flow_analyzer_reconciles_unknown_and_missing_cases_and_chunks() -> None:
    cases = [
        {
            "id": f"tc_{i:03d}",
            "test_id": f"SYN-{i:03d}",
            "title": f"Synthetic workflow step {i}",
            "dimension": "happy_path",
            "category": "Functional",
            "persona": "standard_user",
            "preconditions": f"Precondition {i}",
            "navigation_goal": f"Execute synthetic navigation step {i}",
            "expected_observable_assertion": f"Observe synthetic confirmation {i}",
            "source_req_ids": ["REQ-01"],
            "approved": True,
            "execution_mode": "ui_db" if i == 2 else "ui",
            "db_checks": [{"label": "chk", "query": "SELECT 1"}] if i == 2 else [],
        }
        for i in range(1, 65)
    ]
    run = {
        "id": "sit_chunk_test",
        "title": "Large Synthetic Run",
        "target_url": "https://example.test",
        "model_pairing": {
            "provider": "agy",
            "worker_model": "gemini-4-neon-medium",
            "reviewer_model": "gemini-4-neon-high",
            "browser_model": "gemini-4-neon-medium",
            "signoff_model": "gemini-4-neon-low",
        },
        "requirements": [{"req_id": "REQ-01", "title": "Core Flow"}],
        "test_cases": cases,
        "flow_analysis": None,
    }

    est = estimate_flow_analysis(run)
    assert est.approved_count == 64
    assert est.chunk_count >= 2
    assert est.estimated_calls == est.chunk_count + 1
    assert est.has_cached is False
    assert est.is_stale is False

    calls = {"chunk": 0, "merge": 0}

    def _resolver(schema: type[BaseModel], messages: list[Any]) -> Any:
        if schema is _LLMChunkFlowResponse:
            calls["chunk"] += 1
            text = str(messages[-1].content)
            tids = [
                line[2:].split("|")[0].strip()
                for line in text.splitlines()
                if line.startswith("- SYN-")
            ]
            # Deliberately drop the last TID in chunk 1 & inject a bogus TID to verify reconciliation
            kept = tids[:-1] if calls["chunk"] == 1 else tids
            return _LLMChunkFlowResponse(
                summary=f"Chunk {calls['chunk']} analyzed",
                flows=[
                    _LLMFlowDraft(
                        name=f"Core Journey Part {calls['chunk']}",
                        description="Synthetic flow",
                        dependency_notes="Run in order",
                        test_ids=[*kept, "NON_EXISTENT_999"],
                    )
                ],
                triage=[
                    _LLMCaseTriage(
                        test_id=tid,
                        automability="multi_role" if tid == "SYN-003" else "ui_ready",
                        reason="Checked",
                    )
                    for tid in kept
                ],
            )
        calls["merge"] += 1
        keys = [
            line.split("|")[0].replace("-", "").strip()
            for line in str(messages[-1].content).splitlines()
            if line.startswith("- c")
        ]
        return _LLMMergeResponse(
            summary="Merged all chunks into one ordered journey.",
            flows=[
                _LLMMergeFlowDraft(
                    name="Unified Core Journey",
                    description="Ordered flow across chunks",
                    dependency_notes="Start with SYN-001",
                    source_flow_keys=keys,
                )
            ],
        )

    result = await analyze_test_flows(run, llm_factory=lambda **_: _FakeLLM(_resolver))
    assert calls["chunk"] == est.chunk_count
    assert calls["merge"] == 1
    all_assigned = [cid for fl in result.flows for cid in fl.test_case_ids]
    assert len(all_assigned) == 64
    assert len(set(all_assigned)) == 64
    # TC #2 had execution_mode="ui_db" -> deterministically preserved as needs_db
    assert result.case_triage["tc_002"].automability == "needs_db"
    # TC #3 was triaged by LLM as multi_role
    assert result.case_triage["tc_003"].automability == "multi_role"


def test_api_flow_endpoints_and_sequential_stop_on_failure(tmp_path: Path) -> None:
    test_db = SitDatabase(db_path=tmp_path / "phase1.sqlite")
    executed_requests: list[BrowserRunRequest] = []
    outcomes_by_tid: dict[str, str] = {}

    class _StubBrowserAgent:
        async def stream_run(self, request: BrowserRunRequest) -> AsyncIterator[dict[str, Any]]:
            executed_requests.append(request)
            outcome = outcomes_by_tid.get(request.test_id, "test_passed")
            yield {
                "event": "browser.started",
                "data": {
                    "run_id": f"br_{request.test_id}",
                    "test_case_id": request.test_case_id,
                    "test_id": request.test_id,
                    "worker_name": request.worker_name,
                    "persona": request.persona,
                    "start_url": request.start_url,
                    "allowed_hosts": ["example.test"],
                    "max_steps": request.max_steps,
                },
            }
            res = BrowserRunResult(
                run_id=f"br_{request.test_id}",
                test_case_id=request.test_case_id,
                test_id=request.test_id,
                worker_name=request.worker_name,
                persona=request.persona,
                outcome=outcome,  # type: ignore[arg-type]
                failure_reason="premature_verdict" if outcome == "bug_detected" else None,
                steps_taken=1,
                max_steps=request.max_steps,
                evidence_summary=f"Synthetic {outcome} for {request.test_id}",
            )
            yield {"event": "browser.completed", "data": res.model_dump(mode="json")}

    def _flow_llm_resolver(schema: type[BaseModel], _messages: list[Any]) -> Any:
        if schema is _LLMChunkFlowResponse:
            return _LLMChunkFlowResponse(
                summary="Single flow",
                flows=[
                    _LLMFlowDraft(
                        name="Checkout Flow",
                        description="Login then checkout",
                        dependency_notes="TC-03 first, then TC-01, then TC-02",
                        test_ids=["TC-03", "TC-01", "TC-02"],
                    )
                ],
                triage=[
                    _LLMCaseTriage(test_id="TC-03", automability="ui_ready", reason="UI check"),
                    _LLMCaseTriage(test_id="TC-01", automability="ui_ready", reason="UI check"),
                    _LLMCaseTriage(test_id="TC-02", automability="manual_review", reason="Log check"),
                ],
            )
        raise RuntimeError(f"Unexpected schema {schema}")

    app.dependency_overrides[get_db] = lambda: test_db
    app.dependency_overrides[get_llm_factory] = lambda: (lambda **_: _FakeLLM(_flow_llm_resolver))
    app.dependency_overrides[get_agent_builder] = lambda: (lambda _dir: _StubBrowserAgent())

    try:
        with TestClient(app, base_url="http://localhost") as client:
            import asyncio

            asyncio.run(test_db.init())
            create_resp = client.post(
                "/api/runs",
                json={
                    "title": "Phase 1 API Test",
                    "preset": "custom",
                    "target_url": "https://example.test",
                    "pasted_spec": "Synthetic spec",
                },
            )
            assert create_resp.status_code == 201
            run_id = create_resp.json()["id"]

            put_resp = client.put(
                f"/api/runs/{run_id}/test-cases",
                json={
                    "test_cases": [
                        {
                            "test_id": "TC-01",
                            "dimension": "happy_path",
                            "category": "Functional",
                            "title": "First case",
                            "severity": "high",
                            "persona": "user_a",
                            "navigation_goal": "Open home page and check banner",
                            "expected_observable_assertion": "Banner is visible",
                            "source_req_ids": ["REQ-01"],
                            "approved": True,
                        },
                        {
                            "test_id": "TC-02",
                            "dimension": "negative_auth",
                            "category": "Security",
                            "title": "Second case",
                            "severity": "medium",
                            "persona": "user_b",
                            "navigation_goal": "Attempt restricted route",
                            "expected_observable_assertion": "Access denied shown",
                            "source_req_ids": ["REQ-01"],
                            "approved": True,
                        },
                        {
                            "test_id": "TC-03",
                            "dimension": "happy_path",
                            "category": "Integration",
                            "title": "Third case",
                            "severity": "high",
                            "persona": "user_a",
                            "navigation_goal": "Setup initial item",
                            "expected_observable_assertion": "Item created",
                            "source_req_ids": ["REQ-02"],
                            "approved": True,
                        },
                    ]
                },
            )
            assert put_resp.status_code == 200
            saved_tcs = put_resp.json()["test_cases"]
            assert [t["category"] for t in saved_tcs] == ["Functional", "Security", "Integration"]
            id_by_tid = {t["test_id"]: t["id"] for t in saved_tcs}

            # 1. Estimate before analyzing (0 LLM calls)
            est_resp = client.get(f"/api/runs/{run_id}/flows/estimate")
            assert est_resp.status_code == 200
            est = est_resp.json()
            assert est["approved_count"] == 3
            assert est["estimated_calls"] == 1
            assert est["has_cached"] is False
            assert est["is_stale"] is False

            # 2a. A second click while an analysis is in flight is refused (no duplicate LLM spend)
            _FLOW_ANALYSIS_RUNS.add(run_id)
            try:
                assert client.post(f"/api/runs/{run_id}/flows/analyze").status_code == 409
            finally:
                _FLOW_ANALYSIS_RUNS.discard(run_id)

            # 2. Run opt-in AI Flow analysis
            an_resp = client.post(f"/api/runs/{run_id}/flows/analyze")
            assert an_resp.status_code == 200
            assert run_id not in _FLOW_ANALYSIS_RUNS  # lock released
            an = an_resp.json()
            assert len(an["flows"]) == 1
            assert an["flows"][0]["test_ids"] == ["TC-03", "TC-01", "TC-02"]
            assert an["case_triage"][id_by_tid["TC-02"]]["automability"] == "manual_review"

            # Cached on GET /api/runs/{id}
            run_data = client.get(f"/api/runs/{run_id}").json()
            assert run_data["flow_analysis"]["fingerprint"] == an["fingerprint"]

            # 3. Sequential execution preserves requested order + readonly_mode + stop_on_failure=True
            executed_requests.clear()
            outcomes_by_tid.clear()
            outcomes_by_tid["TC-03"] = "bug_detected"

            exec_resp = client.post(
                f"/api/runs/{run_id}/execute",
                json={
                    "test_case_ids": [id_by_tid["TC-03"], id_by_tid["TC-01"], id_by_tid["TC-02"]],
                    "concurrency": 2,
                    "execution_order": "sequential",
                    "stop_on_failure": True,
                    "headless": True,
                    "readonly_mode": True,
                },
            )
            assert exec_resp.status_code == 200
            assert [r.test_id for r in executed_requests] == ["TC-03"]
            assert executed_requests[0].readonly_mode is True
            assert "Sequential flow stopped after TC-03" in exec_resp.text

            # 4. Sequential execution with stop_on_failure=False continues through all 3 in exact order
            executed_requests.clear()
            exec_resp2 = client.post(
                f"/api/runs/{run_id}/execute",
                json={
                    "test_case_ids": [id_by_tid["TC-03"], id_by_tid["TC-01"], id_by_tid["TC-02"]],
                    "concurrency": 1,
                    "execution_order": "sequential",
                    "stop_on_failure": False,
                    "headless": True,
                    "readonly_mode": False,
                },
            )
            assert exec_resp2.status_code == 200
            assert [r.test_id for r in executed_requests] == ["TC-03", "TC-01", "TC-02"]
            assert all(r.readonly_mode is False for r in executed_requests)

            # 5. Editing a test case marks cached flow analysis stale
            updated_tcs = [{**t, "title": t["title"] + " (edited)"} for t in saved_tcs]
            client.put(f"/api/runs/{run_id}/test-cases", json={"test_cases": updated_tcs})
            est_after = client.get(f"/api/runs/{run_id}/flows/estimate").json()
            assert est_after["has_cached"] is True
            assert est_after["is_stale"] is True
    finally:
        app.dependency_overrides.clear()
