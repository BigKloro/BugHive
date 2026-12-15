"""Read-only guard: auth allowance is tight, GraphQL queries pass, mutations stay blocked."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from app.browser.agent import PlaywrightBrowserAgent
from app.browser.guardrails import is_readonly_request_allowed as ok
from app.browser.schemas import BrowserDecision, BrowserRunRequest
from tests.test_spa_ergonomics import _FakeLLM

H = "https://staging.example.test"
Q = json.dumps({"query": "query Orders { orders { id status } }"})
M = json.dumps({"query": "mutation { cancelOrder(id: 1) { id } }"})


def test_auth_allowance_is_last_segment_only() -> None:
    for path in ("/api/auth/login", "/oauth/token", "/auth/token/refresh", "/api/v1/sessions", "/logout"):
        assert ok("POST", H + path), path
    for path in ("/auth/users/12/delete", "/api/session/cart/items", "/api/payment/token",
                 "/api/orders/token", "/login/reset-everything", "/"):
        assert not ok("POST", H + path), path


def test_query_method_and_cloudflare_challenge_allowed() -> None:
    # Seen on a real SPA (Toolshop): product search uses the HTTP QUERY method behind Cloudflare.
    assert ok("QUERY", H + "/products/search")
    assert ok("POST", H + "/cdn-cgi/challenge-platform/h/b/jsd/oneshot/abc/0.1:2:xyz/def")
    assert not ok("POST", H + "/api/cdn-cgi/orders")


def test_graphql_queries_pass_writes_and_unknown_blocked() -> None:
    assert ok("POST", H + "/graphql", Q)
    assert ok("POST", H + "/api/gql", json.dumps({"query": "{ me { name } }"}))
    assert ok("POST", H + "/graphql", json.dumps([json.loads(Q), {"query": "query { b }"}]))
    # the word inside a string literal or comment does not count
    assert ok("POST", H + "/graphql", json.dumps({"query": 'query { search(q: "mutation x") { id } } # mutation'}))
    assert not ok("POST", H + "/graphql", M)
    assert not ok("POST", H + "/graphql", json.dumps({"query": "subscription { orderChanged { id } }"}))
    assert not ok("POST", H + "/graphql", json.dumps([json.loads(Q), json.loads(M)]))
    assert not ok("POST", H + "/graphql", json.dumps({"query": "query A { a } mutation B { b }"}))
    persisted = {"extensions": {"persistedQuery": {"version": 1, "sha256Hash": "abc"}}}
    assert not ok("POST", H + "/graphql", json.dumps(persisted))
    assert not ok("POST", H + "/graphql", "not json")
    assert not ok("POST", H + "/graphql", None)


PAGE = """<!doctype html><html><body><h1>Orders</h1><p id="out"></p><script>
const post = (body) => fetch('/graphql', {method: 'POST', headers: {'Content-Type': 'application/json'},
  body: JSON.stringify(body)}).then(r => r.json()).catch(() => ({blocked: true}));
Promise.all([post({query: 'query { orders { id } }'}), post({query: 'mutation { cancelOrder(id: 1) { id } }'})])
  .then(([q, m]) => { document.getElementById('out').textContent =
    'query:' + (q.blocked ? 'blocked' : 'ok') + ' mutation:' + (m.blocked ? 'blocked' : 'ok'); });
</script></body></html>"""


@pytest.fixture
def gql_app() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._send(PAGE.encode(), "text/html")

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._send(b'{"data": {}}', "application/json")

        def _send(self, raw: bytes, ctype: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *a: Any) -> None:
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/"
    srv.shutdown()


async def test_browser_readonly_lets_graphql_query_through(gql_app: str, tmp_path: Path) -> None:
    llm = _FakeLLM(lambda prompt, step: BrowserDecision(
        thought="wait", action="wait", text_value="1") if "query:" not in prompt else BrowserDecision(
        thought="done", action="finish", outcome="test_passed", evidence_summary="Saw query result."))
    result = await PlaywrightBrowserAgent(llm_factory=llm.factory, artifacts_dir=tmp_path).run(BrowserRunRequest(
        test_id="TC-RO", navigation_goal="Open the orders page", expected_observable_assertion="Orders listed",
        start_url=gql_app, readonly_mode=True, save_screenshots=False, max_steps=4,
    ))
    assert "query:ok mutation:blocked" in llm.prompts[-1]
    assert any("BLOCKED(read-only) POST /graphql" in n for n in result.network_summary)
