"""Offline unit and local Playwright integration tests for Deep API Log Capture and Assertions."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from langchain_core.messages import BaseMessage

from app.browser.agent import PlaywrightBrowserAgent
from app.browser.api_logs import (
    MAX_API_LOGS,
    MAX_EXCERPT_CHARS,
    ApiCheckSpec,
    ApiLogEntry,
    evaluate_api_checks,
    extract_json_path,
    redact_payload_excerpt,
    redact_url_path_and_query,
)
from app.browser.schemas import BrowserDecision, BrowserRunRequest

RUNTIME_SECRET = "s3cret-runtime-pw"


# --- URL Redaction ---------------------------------------------------------------------------


def test_redact_url_path_and_query() -> None:
    assert redact_url_path_and_query("https://shop.example.com/api/orders") == "/api/orders"
    assert redact_url_path_and_query("https://shop.example.com") == "/"

    raw_url = (
        "https://shop.example.com/api/orders/123"
        "?page=2&token=tok123&auth_code=a1&api_key=k9&client_secret=s8"
        "&password=p7&passwd=p6&pwd=p5&session_id=sid4&cookie=c3&sig=sg2&signature=sg1"
        "&status=paid#access_token=fragsecret"
    )
    redacted = redact_url_path_and_query(raw_url)
    assert redacted.startswith("/api/orders/123?")
    assert "page=2" in redacted
    assert "status=paid" in redacted
    for leaked in ("tok123", "a1", "k9", "s8", "p7", "p6", "p5", "sid4", "c3", "sg2", "sg1", "fragsecret"):
        assert leaked not in redacted
    assert "token=[REDACTED]" in redacted
    assert "api_key=[REDACTED]" in redacted
    assert "signature=[REDACTED]" in redacted

    # Runtime secrets in path segment and non-sensitive query parameter are also masked.
    with_secret = redact_url_path_and_query(
        f"https://shop.example.com/api/users/{RUNTIME_SECRET}/profile?note=hello-{RUNTIME_SECRET}&ok=1",
        secrets=[RUNTIME_SECRET],
    )
    assert RUNTIME_SECRET not in with_secret
    assert with_secret == "/api/users/[REDACTED]/profile?note=hello-[REDACTED]&ok=1"


# --- Payload Redaction & Truncation ----------------------------------------------------------


def test_redact_payload_excerpt_json_nested_and_lists() -> None:
    assert redact_payload_excerpt(None) is None
    assert redact_payload_excerpt("") is None
    assert redact_payload_excerpt("   \n\t  ") is None

    payload = {
        "user": {
            "username": "alice",
            "password": "pw1",
            "passwd": "pw2",
            "pwd": "pw3",
            "credentials": {
                "secret": "sec1",
                "token": "tok1",
                "refresh_token": "ref1",
                "accessToken": "acc1",
                "authorization": "Bearer jwt-123",
                "cookie": "sid=abc",
                "set-cookie": "sid=xyz",
                "api_key": "ak1",
                "apikey": "ak2",
                "api-key": "ak3",
                "access_key": "ack1",
                "private_key": "pk1",
                "cvv": "999",
                "cvc": "888",
                "card_number": "4111111111111111",
                "cardnumber": "4111111111111111",
                "iban": "DE89370400440532013000",
                "ssn": "123-45-6789",
            },
        },
        "items": [
            {"sku": "BK-01", "note": f"typed {RUNTIME_SECRET}", "item_token": "itok"},
        ],
        "total": 29.99,
    }
    excerpt = redact_payload_excerpt(
        json.dumps(payload),
        content_type="application/json; charset=utf-8",
        secrets=[RUNTIME_SECRET],
    )
    assert excerpt is not None
    parsed = json.loads(excerpt)
    assert parsed["user"]["username"] == "alice"
    assert parsed["user"]["password"] == "[REDACTED]"
    assert parsed["user"]["passwd"] == "[REDACTED]"
    assert parsed["user"]["pwd"] == "[REDACTED]"
    for k, v in parsed["user"]["credentials"].items():
        assert v == "[REDACTED]", f"Expected key {k!r} to be redacted"
    assert parsed["items"][0] == {"sku": "BK-01", "note": "typed [REDACTED]", "item_token": "[REDACTED]"}
    assert parsed["total"] == 29.99

    for leaked in (
        "pw1",
        "pw2",
        "pw3",
        "sec1",
        "tok1",
        "ref1",
        "acc1",
        "jwt-123",
        "sid=abc",
        "sid=xyz",
        "ak1",
        "ak2",
        "ak3",
        "ack1",
        "pk1",
        "999",
        "888",
        "4111111111111111",
        "DE89370400440532013000",
        "123-45-6789",
        "itok",
        RUNTIME_SECRET,
    ):
        assert leaked not in excerpt

    # Valid JSON detected even when content-type is omitted.
    auto_json = redact_payload_excerpt('[{"token": "t1", "ok": true}]')
    assert auto_json == '[{"token":"[REDACTED]","ok":true}]'


def test_redact_payload_excerpt_form_and_plain_text() -> None:
    form = f"username=alice&password=supersecret&csrf_token=csrf99&note=with-{RUNTIME_SECRET}"
    form_redacted = redact_payload_excerpt(
        form,
        content_type="application/x-www-form-urlencoded",
        secrets=[RUNTIME_SECRET],
    )
    assert form_redacted is not None
    assert "username=alice" in form_redacted
    assert "password=[REDACTED]" in form_redacted
    assert "csrf_token=[REDACTED]" in form_redacted
    assert "note=with-[REDACTED]" in form_redacted
    for leaked in ("supersecret", "csrf99", RUNTIME_SECRET):
        assert leaked not in form_redacted

    plain = (
        f"Authorization: Bearer eyJsecret.jwt.val\n"
        f"password=plainpw&access_token=plaintok\n"
        f"<auth><cvv>777</cvv></auth>\n"
        f"echo={RUNTIME_SECRET}"
    )
    plain_redacted = redact_payload_excerpt(
        plain,
        content_type="text/plain",
        secrets=[RUNTIME_SECRET],
    )
    assert plain_redacted is not None
    assert "Authorization: Bearer [REDACTED]" in plain_redacted
    assert "password=[REDACTED]" in plain_redacted
    assert "access_token=[REDACTED]" in plain_redacted
    assert "<cvv>[REDACTED]</cvv>" in plain_redacted
    assert "echo=[REDACTED]" in plain_redacted
    for leaked in ("eyJsecret.jwt.val", "plainpw", "plaintok", "777", RUNTIME_SECRET):
        assert leaked not in plain_redacted

    # Malformed JSON falls back safely to inline redaction without leaking tokens.
    broken_json = '{"token": "leaked-broken-tok", "unclosed": '
    broken_redacted = redact_payload_excerpt(broken_json, content_type="application/json")
    assert broken_redacted is not None
    assert "leaked-broken-tok" not in broken_redacted
    assert "[REDACTED]" in broken_redacted


def test_redact_payload_excerpt_truncation_4kb() -> None:
    big_payload = json.dumps({"password": "hidden", "blob": "A" * (MAX_EXCERPT_CHARS + 1000)})
    excerpt = redact_payload_excerpt(big_payload, content_type="application/json")
    assert excerpt is not None
    assert len(excerpt) == MAX_EXCERPT_CHARS
    assert excerpt.endswith("... [truncated]")
    assert "hidden" not in excerpt
    assert '"password":"[REDACTED]"' in excerpt

    small = redact_payload_excerpt("x" * 100, content_type="text/plain", max_chars=40)
    assert small is not None
    assert len(small) == 40
    assert small.endswith("... [truncated]")


# --- JSON Path Extraction --------------------------------------------------------------------


def test_extract_json_path() -> None:
    doc = {
        "data": {
            "order": {"status": "PAID", "total": 29.99, "paid": True},
            "nullable": None,
            "zero": 0,
            "empty": "",
            "flag": False,
            "first-name": "Alice",
        },
        "items": [
            {"id": "A1", "sku": "SKU-01"},
            {"id": "B2", "sku": "SKU-02"},
        ],
        "matrix": [[10, 20], [30, 40]],
        "numdict": {"0": "dict-zero"},
    }

    assert extract_json_path(doc, "$") == (True, doc)
    assert extract_json_path(doc, "data.order.status") == (True, "PAID")
    assert extract_json_path(doc, "$.data.order.status") == (True, "PAID")
    assert extract_json_path(doc, "items[0].id") == (True, "A1")
    assert extract_json_path(doc, "$.items[1].sku") == (True, "SKU-02")
    assert extract_json_path(doc, "items.0.id") == (True, "A1")
    assert extract_json_path(doc, "items.1.sku") == (True, "SKU-02")
    assert extract_json_path(doc, "matrix[1][0]") == (True, 30)
    assert extract_json_path(doc, "numdict.0") == (True, "dict-zero")
    assert extract_json_path(doc, "data['first-name']") == (True, "Alice")
    assert extract_json_path([{"id": 9}], "$[0].id") == (True, 9)

    # Falsy values still report found=True.
    assert extract_json_path(doc, "data.nullable") == (True, None)
    assert extract_json_path(doc, "data.zero") == (True, 0)
    assert extract_json_path(doc, "data.empty") == (True, "")
    assert extract_json_path(doc, "data.flag") == (True, False)

    # Missing paths / invalid indices / malformed expressions return (False, None).
    for bad in (
        "",
        "   ",
        "data.missing",
        "items[99].id",
        "items[-1].id",
        "items[abc].id",
        "items.99.id",
        "data.order[0]",
        "data..order",
        "items[0",
        "$bad",
    ):
        assert extract_json_path(doc, bad) == (False, None), f"Expected miss for {bad!r}"


# --- Deterministic API Check Evaluator -------------------------------------------------------


def test_evaluate_api_checks_comprehensive() -> None:
    logs = [
        ApiLogEntry(
            step_number=1,
            method="POST",
            path="/api/orders?mode=draft",
            status=400,
            ok=False,
            response_excerpt='{"data":{"status":"INVALID","total":0}}',
        ),
        ApiLogEntry(
            step_number=2,
            method="GET",
            path="/api/v2/items?page=1",
            status=200,
            ok=True,
            response_excerpt='{"items":[{"sku":"SKU-1","available":true,"note":null,"blank":"  "}],"message":"Loaded Successfully"}',
        ),
        ApiLogEntry(
            step_number=3,
            method="POST",
            path="/api/orders/ORD-77?expand=items",
            status=201,
            ok=True,
            response_excerpt='{"data":{"id":"ORD-77","status":"PAID","total":29.99,"confirmed":true}}',
        ),
        ApiLogEntry(
            step_number=4,
            method="POST",
            path="/api/auth/login",
            status=401,
            ok=False,
            response_excerpt='{"error":{"code":"BAD_CREDENTIALS"}}',
        ),
        ApiLogEntry(
            step_number=5,
            method="GET",
            path="/api/plain-error",
            status=500,
            ok=False,
            response_excerpt="Internal Server Error",
        ),
    ]

    checks = [
        # 1. Substring path + status + equals + latest-match preference (step 3 beats step 1 failure)
        ApiCheckSpec(
            id="c1",
            label="Order created as PAID",
            method="POST",
            path_pattern="/api/orders",
            expected_status=201,
            json_path="data.status",
            operator="equals",
            expected_value="PAID",
        ),
        # 2. Glob path (path-without-query match) + numeric Decimal equality (29.99 == 29.990)
        ApiCheckSpec(
            id="c2",
            label="Order total precision match",
            method="POST",
            path_pattern="/api/orders/*",
            expected_status=201,
            json_path="$.data.total",
            operator="equals",
            expected_value="29.990",
        ),
        # 3. Lowercase bool match
        ApiCheckSpec(
            id="c3",
            label="Order confirmed boolean",
            method="ANY",
            path_pattern="/api/orders/*",
            json_path="data.confirmed",
            operator="equals",
            expected_value="TRUE",
        ),
        # 4. Glob `?` + contains operator (case-insensitive)
        ApiCheckSpec(
            id="c4",
            label="Items message contains loaded",
            method="GET",
            path_pattern="/api/v?/items",
            expected_status=200,
            json_path="message",
            operator="contains",
            expected_value="loaded",
        ),
        # 5. exists operator passes even when value is null
        ApiCheckSpec(
            id="c5",
            label="Note key exists",
            method="GET",
            path_pattern="/api/v2/items",
            json_path="items[0].note",
            operator="exists",
        ),
        # 6. not_null fails on null / whitespace
        ApiCheckSpec(
            id="c6",
            label="Blank field not null fails",
            method="GET",
            path_pattern="/api/v2/items",
            json_path="items[0].blank",
            operator="not_null",
        ),
        # 7. not_null passes on non-empty ID
        ApiCheckSpec(
            id="c7",
            label="Order ID not null",
            method="POST",
            path_pattern="/api/orders/*",
            expected_status=201,
            json_path="data.id",
            operator="not_null",
        ),
        # 8. No expected_status WITH json_path allows 401 error payload assertion
        ApiCheckSpec(
            id="c8",
            label="Login error code asserted on 401",
            method="POST",
            path_pattern="/api/auth/login",
            json_path="error.code",
            operator="equals",
            expected_value="BAD_CREDENTIALS",
        ),
        # 9. No expected_status and no json_path requires 2xx/3xx -> fails on 401
        ApiCheckSpec(
            id="c9",
            label="Login 2xx fails on 401",
            method="POST",
            path_pattern="/api/auth/login",
        ),
        # 10. Non-JSON response body when json_path is set
        ApiCheckSpec(
            id="c10",
            label="Non-JSON fails clearly",
            method="GET",
            path_pattern="/api/plain-error",
            json_path="error.code",
            operator="exists",
        ),
        # 11. Missing request failure (wrong method)
        ApiCheckSpec(
            id="c11",
            label="DELETE never called",
            method="DELETE",
            path_pattern="/api/orders",
            expected_status=204,
        ),
    ]

    results = evaluate_api_checks(checks, logs)
    by_id = {r.check_id: r for r in results}

    assert by_id["c1"].passed is True
    assert by_id["c1"].matched_step == 3
    assert by_id["c1"].matched_status == 201
    assert 'POST /api/orders -> status 201 & data.status equals "PAID"' == by_id["c1"].expected_summary

    assert by_id["c2"].passed is True
    assert by_id["c3"].passed is True
    assert by_id["c4"].passed is True
    assert by_id["c5"].passed is True
    assert by_id["c6"].passed is False
    assert "null/empty" in by_id["c6"].actual_summary
    assert by_id["c7"].passed is True
    assert by_id["c8"].passed is True
    assert by_id["c8"].matched_status == 401

    assert by_id["c9"].passed is False
    assert by_id["c9"].matched_status == 401

    assert by_id["c10"].passed is False
    assert by_id["c10"].error == "Response body is not valid JSON"
    assert "Response body is not valid JSON" in by_id["c10"].actual_summary

    assert by_id["c11"].passed is False
    assert by_id["c11"].matched_method is None
    assert by_id["c11"].actual_summary == "No matching API request observed during execution."


def test_evaluate_api_checks_latest_failure_details_and_dict_inputs() -> None:
    logs = [
        {"step_number": 1, "method": "POST", "path": "/api/pay", "status": 400, "ok": False, "response_excerpt": '{"status":"BAD"}'},
        {"step_number": 4, "method": "POST", "path": "/api/pay", "status": 500, "ok": False, "response_excerpt": '{"status":"CRASH"}'},
    ]
    checks = [
        {
            "label": "Payment succeeds",
            "method": "POST",
            "path_pattern": "/api/pay",
            "expected_status": 200,
            "json_path": "status",
            "operator": "equals",
            "expected_value": "OK",
        }
    ]
    res = evaluate_api_checks(checks, logs)[0]
    assert res.passed is False
    assert res.matched_step == 4
    assert res.matched_status == 500
    assert "CRASH" in res.actual_summary


# --- Local HTTP Server + Real Playwright Headless Browser Integration Tests ------------------


API_APP_HTML = """<!doctype html>
<html><head><title>API Capture Fixture</title></head><body>
<main>
  <h1>Order Console</h1>
  <input id="username" placeholder="Username">
  <input id="password" type="password" placeholder="Password">
  <button id="btn-login" onclick="doLogin()">Sign In</button>
  <button id="btn-order" onclick="doOrder()">Create Order</button>
  <button id="btn-burst" onclick="doBurst()">Burst 60</button>
  <div id="status">Idle</div>
</main>
<script>
async function doLogin() {
  const username = document.getElementById('username').value;
  const password = document.getElementById('password').value;
  const res = await fetch('/api/auth/login?token=url-tok-secret&mode=test', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': 'Bearer header-jwt-secret'
    },
    body: JSON.stringify({ username, password, cvv: '999', role: 'buyer' })
  });
  const data = await res.json();
  document.getElementById('status').textContent = 'Logged in: ' + data.user;
}

async function doOrder() {
  const createRes = await fetch('/api/orders?api_key=query-api-key', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sku: 'SKU-1', qty: 2 })
  });
  const created = await createRes.json();
  const getRes = await fetch('/api/orders/' + created.data.order_id + '?sig=hmac-secret');
  const fetched = await getRes.json();
  document.getElementById('status').textContent = 'Order ' + fetched.order_id + ' ' + fetched.status;
}

async function doBurst() {
  const first = [];
  for (let i = 1; i <= 59; i++) {
    first.push(fetch('/api/ping?i=' + i));
  }
  await Promise.all(first);
  await fetch('/api/ping?i=60');
  document.getElementById('status').textContent = 'Burst complete';
}
</script>
</body></html>"""


@pytest.fixture(scope="module")
def local_api_server() -> Iterator[str]:
    class ApiFixtureHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/app":
                raw = API_APP_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if parsed.path == "/api/orders/ORD-77":
                self._send_json(
                    200,
                    {
                        "order_id": "ORD-77",
                        "status": "PAID",
                        "note": f"verified with {RUNTIME_SECRET}",
                    },
                )
                return
            if parsed.path == "/api/ping":
                self._send_json(200, {"pong": parsed.query})
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            body = json.loads(raw_body)
            if parsed.path == "/api/auth/login":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "user": body.get("username", ""),
                        "access_token": "resp-tok-secret",
                        "refresh_token": "resp-ref-secret",
                        "authorization": self.headers.get("Authorization", ""),
                    },
                )
                return
            if parsed.path == "/api/orders":
                self._send_json(
                    201,
                    {
                        "data": {
                            "order_id": "ORD-77",
                            "status": "PAID",
                            "total": 29.99,
                        },
                        "items": [{"sku": body.get("sku"), "qty": body.get("qty")}],
                    },
                )
                return
            self._send_json(404, {"error": "not_found"})

    class _BurstServer(ThreadingHTTPServer):
        # Default listen backlog is 5: on Windows the 59-request burst gets connections reset,
        # so some responses never reach Playwright and the cap test drops entries.
        request_queue_size = 128

    server = _BurstServer(("127.0.0.1", 0), ApiFixtureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/app"
    server.shutdown()
    server.server_close()


Script = Callable[[str, int], BrowserDecision]


class _FakeBrowserLLM:
    def __init__(self, script: Script) -> None:
        self._script = script
        self._calls = 0

    def factory(self, role: str = "browser", pairing: Any = None) -> _FakeBrowserLLM:
        assert role == "browser"
        return self

    def with_structured_output(self, schema: type) -> _FakeBrowserLLM:
        assert schema is BrowserDecision
        return self

    async def ainvoke(self, messages: list[BaseMessage]) -> BrowserDecision:
        self._calls += 1
        return self._script(str(messages[-1].content), self._calls)


def _eid(prompt: str, dom_id: str) -> int:
    match = re.search(rf"\[(\d+)\] <\w+[^>]*id={dom_id}\b", prompt)
    assert match, f"{dom_id} not in prompt"
    return int(match.group(1))


async def test_playwright_agent_captures_redacted_api_logs_end_to_end(
    local_api_server: str,
    tmp_path: Path,
) -> None:
    def script(prompt: str, step: int) -> BrowserDecision:
        if step == 1:
            return BrowserDecision(
                thought="Fill username",
                action="fill",
                element_id=_eid(prompt, "username"),
                text_value="alice",
            )
        if step == 2:
            return BrowserDecision(
                thought="Fill password using runtime sentinel",
                action="fill",
                element_id=_eid(prompt, "password"),
                text_value="__TEST_PASSWORD__",
            )
        if step == 3:
            return BrowserDecision(
                thought="Click Sign In",
                action="click",
                element_id=_eid(prompt, "btn-login"),
            )
        if step == 4:
            return BrowserDecision(
                thought="Click Create Order",
                action="click",
                element_id=_eid(prompt, "btn-order"),
            )
        return BrowserDecision(
            thought="Order ORD-77 PAID visible",
            action="finish",
            outcome="test_passed" if "Order ORD-77 PAID" in prompt else "bug_detected",
            evidence_summary="Order ORD-77 created and confirmed PAID.",
        )

    llm = _FakeBrowserLLM(script)
    agent = PlaywrightBrowserAgent(llm_factory=llm.factory, artifacts_dir=tmp_path)
    result = await agent.run(
        BrowserRunRequest(
            test_id="TC-API-01",
            navigation_goal="Sign in and create an order.",
            expected_observable_assertion="Status displays Order ORD-77 PAID.",
            start_url=local_api_server,
            save_screenshots=False,
            login_username="alice",
            login_password=RUNTIME_SECRET,
        )
    )

    assert result.outcome == "test_passed", result.evidence_summary
    assert len(result.api_logs) >= 3

    # Verify zero secret leakage across the entire serialized BrowserRunResult.
    dumped = result.model_dump_json()
    for forbidden in (
        RUNTIME_SECRET,
        "url-tok-secret",
        "header-jwt-secret",
        "resp-tok-secret",
        "resp-ref-secret",
        "query-api-key",
        "hmac-secret",
    ):
        assert forbidden not in dumped, f"Secret leaked in BrowserRunResult: {forbidden!r}"

    # Inspect login POST entry.
    login_logs = [e for e in result.api_logs if e["method"] == "POST" and "/api/auth/login" in e["path"]]
    assert len(login_logs) == 1
    login_entry = login_logs[0]
    assert login_entry["step_number"] == 3
    assert login_entry["status"] == 200
    assert login_entry["ok"] is True
    assert login_entry["resource_type"] == "fetch"
    assert isinstance(login_entry["duration_ms"], (int, float)) and login_entry["duration_ms"] >= 0.0
    assert login_entry["timestamp"]
    assert "application/json" in login_entry["content_type"]
    assert login_entry["path"] == "/api/auth/login?token=[REDACTED]&mode=test"

    login_req = json.loads(login_entry["request_excerpt"])
    assert login_req == {
        "username": "alice",
        "password": "[REDACTED]",
        "cvv": "[REDACTED]",
        "role": "buyer",
    }
    login_res = json.loads(login_entry["response_excerpt"])
    assert login_res == {
        "ok": True,
        "user": "alice",
        "access_token": "[REDACTED]",
        "refresh_token": "[REDACTED]",
        "authorization": "[REDACTED]",
    }

    # Inspect order POST and GET entries.
    order_post = next(e for e in result.api_logs if e["method"] == "POST" and "/api/orders" in e["path"])
    assert order_post["step_number"] == 4
    assert order_post["status"] == 201
    assert order_post["path"] == "/api/orders?api_key=[REDACTED]"
    assert json.loads(order_post["request_excerpt"]) == {"sku": "SKU-1", "qty": 2}
    assert json.loads(order_post["response_excerpt"])["data"]["status"] == "PAID"

    order_get = next(e for e in result.api_logs if e["method"] == "GET" and "/api/orders/ORD-77" in e["path"])
    assert order_get["step_number"] == 4
    assert order_get["path"] == "/api/orders/ORD-77?sig=[REDACTED]"
    assert json.loads(order_get["response_excerpt"])["note"] == "verified with [REDACTED]"

    # Deterministic evaluator integrates directly with captured result.api_logs.
    eval_results = evaluate_api_checks(
        [
            ApiCheckSpec(
                id="chk-order",
                label="Order API returns PAID",
                method="POST",
                path_pattern="/api/orders",
                expected_status=201,
                json_path="data.status",
                operator="equals",
                expected_value="PAID",
            ),
            ApiCheckSpec(
                id="chk-total",
                label="Order total matches decimal",
                method="POST",
                path_pattern="/api/orders",
                expected_status=201,
                json_path="data.total",
                operator="equals",
                expected_value="29.990",
            ),
            ApiCheckSpec(
                id="chk-sku",
                label="First item SKU",
                method="POST",
                path_pattern="/api/orders",
                json_path="items[0].sku",
                operator="equals",
                expected_value="SKU-1",
            ),
        ],
        result.api_logs,
    )
    assert all(r.passed for r in eval_results)


async def test_playwright_agent_caps_api_logs_at_max(
    local_api_server: str,
    tmp_path: Path,
) -> None:
    def script(prompt: str, step: int) -> BrowserDecision:
        if step == 1:
            return BrowserDecision(
                thought="Trigger 60 pings",
                action="click",
                element_id=_eid(prompt, "btn-burst"),
            )
        if "Burst complete" not in prompt:
            return BrowserDecision(
                thought="Wait for burst to finish",
                action="wait",
                text_value="500",
            )
        return BrowserDecision(
            thought="Done burst",
            action="finish",
            outcome="test_passed",
            evidence_summary="Burst finished.",
        )

    llm = _FakeBrowserLLM(script)
    agent = PlaywrightBrowserAgent(llm_factory=llm.factory, artifacts_dir=tmp_path)
    result = await agent.run(
        BrowserRunRequest(
            test_id="TC-API-CAP",
            navigation_goal="Click Burst 60.",
            expected_observable_assertion="Status shows Burst complete.",
            start_url=local_api_server,
            save_screenshots=False,
        )
    )

    assert result.outcome == "test_passed"
    assert len(result.api_logs) == MAX_API_LOGS
    # Keeps the latest 50 requests (including i=60, evicting the initial /app document entry).
    assert result.api_logs[-1]["path"] == "/api/ping?i=60"
    assert all(e["path"] != "/app" for e in result.api_logs)
