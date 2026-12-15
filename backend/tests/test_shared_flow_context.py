"""Milestone 2F: captured_vars carried across test cases in sequential flows, never secrets."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.browser.agent import PlaywrightBrowserAgent
from app.browser.guardrails import sanitize_captured_vars
from app.browser.schemas import BrowserDecision, BrowserRunRequest
from tests.test_db_api import FakeAgent, _parse_sse, client, target_db_dsn  # noqa: F401  (fixtures)
from tests.test_spa_ergonomics import _FakeLLM

PW = "pw-zz-77"


def test_sanitize_captured_vars_drops_secrets() -> None:
    raw = {"record_id": "APP-77", "Order_No": " 991 ", "session_token": "x", "api_key": "k", "otp": "123",
           "memo": f"uses {PW}", "shipping_id": "S1", "bad key": "v", "long": "x" * 201, "empty": ""}
    assert sanitize_captured_vars(raw, [PW]) == {"record_id": "APP-77", "order_no": "991", "shipping_id": "S1"}
    assert len(sanitize_captured_vars({f"k{i}": "v" for i in range(30)})) == 10


@pytest.fixture
def page_url() -> Iterator[str]:
    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            raw = b"<!doctype html><html><body><h1>Application APP-77 created</h1></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *a: Any) -> None:
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/"
    srv.shutdown()


async def test_agent_captures_vars_and_reads_upstream_context(page_url: str, tmp_path: Path) -> None:
    llm = _FakeLLM(lambda prompt, step: BrowserDecision(
        thought="created", action="finish", outcome="test_passed", evidence_summary="Application created.",
        captured_vars={"record_id": "APP-77", "session_token": "abc", "memo": f"pw {PW}"},
    ))
    agent = PlaywrightBrowserAgent(llm_factory=llm.factory, artifacts_dir=tmp_path)
    base = {"navigation_goal": "Create an application", "expected_observable_assertion": "Application created",
            "start_url": page_url, "save_screenshots": False, "login_password": PW}
    first = await agent.run(BrowserRunRequest(test_id="TC-01", **base))
    assert first.captured_vars == {"record_id": "APP-77"}

    await agent.run(BrowserRunRequest(test_id="TC-02", upstream_context=first.captured_vars, **base))
    assert "Upstream Flow Context (from earlier tests in this sequential flow): record_id=APP-77" in llm.prompts[-1]
    assert "Upstream Flow Context" not in llm.prompts[0]


def test_execute_sequential_keeps_order_and_feeds_db_checks(
    client: TestClient,  # noqa: F811
    target_db_dsn: str,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = FakeAgent.stream_run

    async def capturing(self: FakeAgent, request: BrowserRunRequest) -> AsyncIterator[dict[str, Any]]:
        async for ev in original(self, request):
            if ev["event"] == "browser.completed" and request.test_id == "TC-01":
                ev["data"]["captured_vars"] = {"record_id": "1"}
            yield ev

    monkeypatch.setattr(FakeAgent, "stream_run", capturing)
    rid = client.post("/api/runs", json={"title": "Flow", "target_url": "http://localhost:5000",
                                         "pasted_spec": "## REQ-1 Flow\nCreate then verify.\n"}).json()["id"]
    ui = {"execution_mode": "ui", "navigation_goal": "Create the order", "expected_observable_assertion": "Order shown"}
    cases = [
        {"test_id": "TC-01", "title": "Create order", **ui},
        {"test_id": "TC-02", "title": "Order row exists", "execution_mode": "db_only", "db_checks": [
            {"label": "row for captured id", "query": "SELECT id FROM orders WHERE id = :record_id",
             "assertion_type": "row_count", "operator": "==", "expected": "1"}]},
        {"test_id": "TC-03", "title": "Approve order", **ui},
    ]
    assert client.put(f"/api/runs/{rid}/test-cases", json={"test_cases": cases}).status_code == 200
    ids = {t["test_id"]: t["id"] for t in client.get(f"/api/runs/{rid}").json()["test_cases"]}

    res = client.post(f"/api/runs/{rid}/execute", json={
        "execution_order": "sequential", "db_dsn": target_db_dsn,
        "test_case_ids": [ids["TC-01"], ids["TC-02"], ids["TC-03"]],
    })
    assert res.status_code == 200
    done = [d for ev, d in _parse_sse(res.text) if ev == "browser.completed"]
    assert [d["test_id"] for d in done] == ["TC-01", "TC-02", "TC-03"]  # user order, DB not hoisted
    assert done[1]["outcome"] == "test_passed", done[1]["evidence_summary"]
    tc03 = next(r for r in FakeAgent.seen if r.test_id == "TC-03")
    assert tc03.upstream_context == {"record_id": "1"}

    # Persisted: captured_vars survive reload, and a rerun of TC-03 alone still gets TC-01's value.
    executions = {e["test_id"]: e for e in client.get(f"/api/runs/{rid}").json()["executions"]}
    assert executions["TC-01"]["captured_vars"] == {"record_id": "1"}
    FakeAgent.seen.clear()
    rerun = client.post(f"/api/runs/{rid}/execute", json={
        "execution_order": "sequential", "test_case_ids": [ids["TC-03"]],
    })
    assert rerun.status_code == 200
    assert FakeAgent.seen[0].upstream_context == {"record_id": "1"}
