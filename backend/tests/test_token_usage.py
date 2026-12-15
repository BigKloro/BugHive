"""Token usage metering: per-case and per-phase aggregates from CLI usage blocks, persisted on the run."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app.browser.schemas import BrowserRunRequest
from app.core.cli_llm import _parse_claude_output
from app.core.usage import TokenUsage, add_phase_usage, metering, record_cli_output
from tests.test_db_api import FakeAgent, _parse_sse, client  # noqa: F401  (fixtures)

CALL = {"usage": {"input_tokens": 10, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 5,
                  "output_tokens": 7}, "total_cost_usd": 0.01, "result": "ok"}


async def test_metering_nests_and_follows_tasks() -> None:
    outer, inner = TokenUsage(), TokenUsage()
    record_cli_output(CALL)  # no open meter: ignored
    with metering(outer):
        record_cli_output(CALL)
        with metering(inner):
            async def in_task() -> None:
                await asyncio.sleep(0)
                record_cli_output(CALL)

            await asyncio.create_task(in_task())  # tasks copy the context, meters are shared objects
            _parse_claude_output(json.dumps(CALL).encode(), structured=False)
    record_cli_output(CALL)  # closed again
    assert (outer.calls, inner.calls) == (3, 2)
    assert outer.total_tokens == 3 * 122 and outer.cost_usd == pytest.approx(0.03)
    totals = add_phase_usage(add_phase_usage({}, "execute", inner), "execute", inner)
    assert totals["execute"]["calls"] == 4
    assert add_phase_usage({}, "signoff", TokenUsage()) == {}  # no calls: nothing stored


def test_execute_stores_usage_per_case_and_per_phase(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_run = FakeAgent.stream_run
    original_signoff = main_mod.generate_signoff_report

    async def metered_run(self: FakeAgent, request: BrowserRunRequest) -> AsyncIterator[dict[str, Any]]:
        record_cli_output(CALL)  # one browser LLM decision per case
        async for ev in original_run(self, request):
            yield ev

    async def metered_signoff(*a: Any, **k: Any) -> dict[str, Any]:
        record_cli_output(CALL)
        return await original_signoff(*a, **k)

    monkeypatch.setattr(FakeAgent, "stream_run", metered_run)
    monkeypatch.setattr(main_mod, "generate_signoff_report", metered_signoff)
    rid = client.post("/api/runs", json={"title": "Usage", "target_url": "http://localhost:5000",
                                         "pasted_spec": "## REQ-1 Login\nUser logs in.\n"}).json()["id"]
    ui = {"execution_mode": "ui", "navigation_goal": "Log in", "expected_observable_assertion": "Inventory shown"}
    cases = [{"test_id": f"TC-0{i}", "title": f"Case {i}", **ui} for i in (1, 2)]
    assert client.put(f"/api/runs/{rid}/test-cases", json={"test_cases": cases}).status_code == 200

    res = client.post(f"/api/runs/{rid}/execute", json={"concurrency": 2})
    assert res.status_code == 200
    done = [d for ev, d in _parse_sse(res.text) if ev == "browser.completed"]
    assert [d["token_usage"]["calls"] for d in done] == [1, 1]  # streamed live, per case

    run = client.get(f"/api/runs/{rid}").json()
    assert [e["token_usage"]["output_tokens"] for e in run["executions"]] == [7, 7]
    assert run["token_usage"]["execute"]["calls"] == 2  # sign-off not double counted
    assert run["token_usage"]["signoff"]["calls"] == 1

    client.post(f"/api/runs/{rid}/execute", json={"concurrency": 2})  # reruns add up on the run
    assert client.get(f"/api/runs/{rid}").json()["token_usage"]["execute"]["calls"] == 4
