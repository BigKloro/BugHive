"""Milestone 2E: api_only execution mode + MySQL / SQL Server read-only DB engines."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import types
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Self

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api_verify import run_api_checks
from app.browser.api_logs import ApiCheckSpec
from app.db_verify.guardrails import DbGuardrailError, detect_db_engine, validate_readonly_sql
from app.db_verify.runner import DbConnectionError, _execute_query_rows, _open_readonly_connection
from tests.test_db_api import FakeAgent, _parse_sse, client  # noqa: F401  (fixture reuse)

TOKEN = "tok-zz-9137"


# ------------------------------------------------------------------ api_only runner


def _handler(req: httpx.Request) -> httpx.Response:
    if req.url.path == "/api/me":
        if req.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"error": "unauthorized"})
        return httpx.Response(200, json={"user": {"name": "maker1"}, "token": TOKEN})
    if req.url.path == "/api/orders" and req.method == "POST":
        return httpx.Response(201, json={"id": 7, "status": "NEW"})
    return httpx.Response(404, json={})


def _run(checks: list[dict[str, Any]], **kw: Any) -> Any:
    return asyncio.run(run_api_checks(
        [ApiCheckSpec.model_validate(c) for c in checks],
        base_url="https://app.test/",
        allowed_hosts=("app.test",),
        placeholders={"api_token": TOKEN},
        transport=httpx.MockTransport(_handler),
        **kw,
    ))


def test_api_only_assertions_placeholders_and_redaction() -> None:
    auth = {"Authorization": "Bearer {{api_token}}"}
    logs, results, blocker = _run([
        {"label": "me ok", "method": "GET", "path_pattern": "/api/me", "headers": auth,
         "expected_status": 200, "json_path": "user.name", "operator": "equals", "expected_value": "maker1"},
        {"label": "no secret field", "method": "GET", "path_pattern": "/api/me", "headers": auth,
         "json_path": "user.password", "operator": "not_exists"},
        {"label": "unauthorized", "method": "GET", "path_pattern": "/api/me", "expected_status": 401},
        {"label": "create", "method": "POST", "path_pattern": "/api/orders", "json_body": {"qty": 1},
         "expected_status": 201, "json_path": "status", "operator": "equals", "expected_value": "PAID"},
    ])
    assert blocker is None
    assert [r.passed for r in results] == [True, True, True, False]
    assert TOKEN not in json.dumps([lg.model_dump() for lg in logs] + [r.model_dump() for r in results])
    assert logs[3].request_excerpt and '"qty"' in logs[3].request_excerpt


def test_api_only_blocks_off_origin_and_readonly_writes() -> None:
    _, results, blocker = _run([{"label": "evil", "method": "GET", "path_pattern": "https://evil.test/x"}])
    assert blocker == "host_blocked" and not results[0].passed
    _, results, blocker = _run(
        [{"label": "write", "method": "POST", "path_pattern": "/api/orders"}], readonly=True
    )
    assert blocker == "api_request_error" and "read-only" in (results[0].error or "")


# ------------------------------------------------------------------ api_only end-to-end


@pytest.fixture
def target() -> Iterator[str]:
    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = json.dumps({"status": "ok"}).encode()
            self.send_response(200 if self.path == "/health" else 404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a: Any) -> None:
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_execute_api_only_skips_browser(client: TestClient, target: str) -> None:  # noqa: F811
    rid = client.post("/api/runs", json={"title": "API suite", "target_url": target,
                                         "pasted_spec": "## REQ-1 Health\nHealth is ok.\n"}).json()["id"]
    bad = client.put(f"/api/runs/{rid}/test-cases", json={"test_cases": [
        {"test_id": "TC-X", "title": "x", "execution_mode": "api_only",
         "api_checks": [{"label": "any", "method": "ANY", "path_pattern": "/health"}]}]})
    assert bad.status_code == 422
    saved = client.put(f"/api/runs/{rid}/test-cases", json={"test_cases": [
        {"test_id": "TC-API", "title": "Health endpoint", "execution_mode": "api_only",
         "api_checks": [{"label": "health ok", "method": "GET", "path_pattern": "/health",
                         "expected_status": 200, "json_path": "status", "operator": "equals",
                         "expected_value": "ok"}]}]})
    assert saved.status_code == 200
    res = client.post(f"/api/runs/{rid}/execute", json={"concurrency": 1, "headless": True})
    assert res.status_code == 200 and FakeAgent.seen == []
    done = next(d for ev, d in _parse_sse(res.text) if ev == "browser.completed")
    assert done["worker_name"] == "api-verifier-1"
    assert done["outcome"] == "test_passed"
    assert done["api_check_results"][0]["matched_status"] == 200
    assert done["api_logs"][0]["path"] == "/health"


# ------------------------------------------------------------------ DB engines


def test_detect_mysql_mssql_and_guardrails() -> None:
    assert detect_db_engine("mysql://ro@db.local:3306/app") == "mysql"
    assert detect_db_engine("mssql://ro@db.local/app") == "mssql"
    assert detect_db_engine("sqlserver://ro@db.local:1433/app") == "mssql"
    with pytest.raises(DbGuardrailError):
        detect_db_engine("mysql:///nohost")
    assert validate_readonly_sql("SELECT TOP 5 id FROM dbo.orders WHERE status = :s")
    for bad in ("SELECT * FROM OPENROWSET('SQLNCLI', 'x', 'y')", "SELECT LOAD_FILE('/etc/passwd')",
                "SELECT id INTO OUTFILE '/tmp/x' FROM t"):
        with pytest.raises(DbGuardrailError):
            validate_readonly_sql(bad)


class _Cur:
    description = (("id",),)

    def __init__(self, log: list[Any]) -> None:
        self.log = log

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *a: object) -> None:
        pass

    def execute(self, sql: str, params: Any = None) -> None:
        self.log.append(("execute", sql, params))

    def fetchmany(self, n: int) -> list[tuple[int]]:
        return [(1,)]


class _Conn:
    def __init__(self, **kw: Any) -> None:
        self.kw, self.log = kw, []

    def cursor(self) -> _Cur:
        return _Cur(self.log)

    def rollback(self) -> None:
        self.log.append(("rollback",))


def test_mysql_and_mssql_connect_readonly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "pymysql", types.SimpleNamespace(connect=lambda **kw: _Conn(**kw)))
    monkeypatch.setitem(sys.modules, "pymssql", types.SimpleNamespace(connect=lambda **kw: _Conn(**kw)))

    my = _open_readonly_connection("mysql://ro:p%40ss@db.local/app", engine="mysql", masked_target="m")
    assert my.kw["password"] == "p@ss" and my.kw["database"] == "app" and my.kw["port"] == 3306
    assert "READ ONLY" in my.kw["init_command"] and "max_execution_time" in my.kw["init_command"]

    ms = _open_readonly_connection("mssql://ro:pw@db.local:1444/app", engine="mssql", masked_target="m")
    assert ms.kw["autocommit"] is False and ms.kw["port"] == "1444"
    cols, rows = _execute_query_rows(ms, engine="mssql", cleaned_sql="SELECT TOP 1 id FROM t WHERE a = :a",
                                     params={"a": 1})
    assert cols == ["id"] and rows == [{"id": 1}]
    assert ms.log[0][1] == "SELECT TOP 1 id FROM t WHERE a = %(a)s" and ms.log[-1] == ("rollback",)


def test_missing_driver_gives_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "pymysql", None)
    with pytest.raises(DbConnectionError, match="pip install pymysql"):
        _open_readonly_connection("mysql://ro@db.local/app", engine="mysql", masked_target="m")


def test_api_only_shows_username_but_masks_password() -> None:
    _, results, _ = asyncio.run(run_api_checks(
        [ApiCheckSpec.model_validate({"label": "me", "method": "GET", "path_pattern": "/api/me",
                                      "headers": {"Authorization": "Bearer {{api_token}}"},
                                      "json_path": "user.name", "operator": "equals", "expected_value": "maker1"})],
        base_url="https://app.test/",
        allowed_hosts=("app.test",),
        placeholders={"api_token": TOKEN, "username": "maker1", "password": "pw-zz-4471"},
        transport=httpx.MockTransport(_handler),
    ))
    assert results[0].passed and '"maker1"' in results[0].actual_summary
    assert TOKEN not in results[0].model_dump_json()


def test_api_only_masks_username_when_asked() -> None:
    _, results, _ = asyncio.run(run_api_checks(
        [ApiCheckSpec.model_validate({"label": "me", "method": "GET", "path_pattern": "/api/me",
                                      "headers": {"Authorization": "Bearer {{api_token}}"},
                                      "json_path": "user.name", "operator": "equals", "expected_value": "maker1"})],
        base_url="https://app.test/",
        allowed_hosts=("app.test",),
        placeholders={"api_token": TOKEN, "username": "maker1"},
        mask_username=True,
        transport=httpx.MockTransport(_handler),
    ))
    assert results[0].passed and "maker1" not in results[0].actual_summary
