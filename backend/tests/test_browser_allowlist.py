"""The host allowlist must hold for redirects and WebSockets, not only for direct requests."""

from __future__ import annotations

import asyncio
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from app.browser.agent import PlaywrightBrowserAgent
from app.browser.guardrails import host_resolver_rules
from app.browser.schemas import BrowserDecision, BrowserRunRequest


def _serve(handler: type[BaseHTTPRequestHandler]) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def sites() -> Iterator[tuple[int, int, list[str]]]:
    """(app port, other port, paths the other server received). Only `localhost:<app port>` is allowed."""
    hits: list[str] = []

    class Other(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path.split("?")[0])
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(b"other")

        def log_message(self, *args: object) -> None:
            pass

    other = _serve(Other)
    other_port = other.server_port

    class App(Other):
        def do_GET(self) -> None:
            host = "localhost" if self.path.startswith("/ok") else "127.0.0.1"
            if "redirect" in self.path:
                self.send_response(302)
                self.send_header("Location", f"http://{host}:{other_port}{self.path}?code=s3cret")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            urls = [f"http://127.0.0.1:{other_port}/direct", f"http://localhost:{other_port}/ok-direct",
                    "/redirect-fetch", "/ok-redirect"]
            script = "".join(f"fetch('{u}').catch(()=>0);" for u in urls)
            script += "".join(
                f"new WebSocket('ws://{h}:{other_port}/{p}');"
                for h, p in (("127.0.0.1", "ws"), ("localhost", "ok-ws"))
            )
            self.wfile.write(f"<a href='/redirect-click'>Leave</a><script>{script}</script>".encode())

    app = _serve(App)
    yield app.server_port, other_port, hits
    for server in (app, other):
        server.shutdown()
        server.server_close()


class _LLM:
    def __init__(self, *decisions: dict[str, Any]) -> None:
        self.decisions = list(decisions)

    def with_structured_output(self, _schema: type) -> _LLM:
        return self

    async def ainvoke(self, _messages: Any) -> BrowserDecision:
        await asyncio.sleep(0.8)
        return BrowserDecision(thought="t", **self.decisions.pop(0))


DONE = {"action": "finish", "outcome": "test_passed", "evidence_summary": "ok"}


async def _run(url: str, tmp_path: Path, llm: _LLM) -> dict[str, Any]:
    agent = PlaywrightBrowserAgent(llm_factory=lambda **_: llm, artifacts_dir=tmp_path)
    case = {"id": "1", "test_id": "T", "title": "t", "persona": "x",
            "navigation_goal": "open page", "expected_observable_assertion": "page open"}
    req = BrowserRunRequest.from_test_case(case, start_url=url, extra_allowed_hosts=[])
    return [ev async for ev in agent.stream_run(req)][-1]["data"]


async def test_subresource_redirect_and_websocket_stay_inside(
    sites: tuple[int, int, list[str]], tmp_path: Path
) -> None:
    app_port, other_port, hits = sites
    result = await _run(f"http://localhost:{app_port}/", tmp_path, _LLM(DONE))
    assert result["outcome"] == "test_passed"
    # Another port on the allowed host is blocked for direct fetches and WebSockets. A redirect hop
    # still reaches it: resolver rules know hosts, not ports, so it is only recorded afterwards.
    assert sorted(hits) == ["/ok-redirect"]
    assert f"Redirect to localhost:{other_port} is outside the allowlist" in result["deviation_notes"]


async def test_start_url_redirect_is_blocked_with_clear_reason(
    sites: tuple[int, int, list[str]], tmp_path: Path
) -> None:
    app_port, other_port, hits = sites
    result = await _run(f"http://localhost:{app_port}/redirect-start", tmp_path, _LLM())
    assert (result["outcome"], result["failure_reason"]) == ("agent_blocked", "host_blocked")
    assert f"127.0.0.1:{other_port}" in result["evidence_summary"]
    assert "s3cret" not in result["evidence_summary"]
    assert result["blocker_action_needed"]
    assert hits == []


async def test_clicked_redirect_is_blocked(sites: tuple[int, int, list[str]], tmp_path: Path) -> None:
    app_port, _, hits = sites
    click = {"action": "click", "element_id": 1, "outcome": "in_progress"}
    result = await _run(f"http://localhost:{app_port}/", tmp_path, _LLM(click, DONE))
    assert (result["outcome"], result["failure_reason"]) == ("agent_blocked", "host_blocked")
    assert "/redirect-click" in result["evidence_summary"]
    assert "/redirect-click" not in hits


def test_resolver_rules_cannot_be_widened() -> None:
    assert host_resolver_rules(["app.test", "*", "a,EXCLUDE *", "*.evil.test"]) == (
        "MAP * ~NOTFOUND, EXCLUDE app.test"
    )
    assert host_resolver_rules(["bücher.example"]).endswith("EXCLUDE xn--bcher-kva.example")


async def test_ipv6_target_is_reachable(tmp_path: Path) -> None:
    class Server6(ThreadingHTTPServer):
        address_family = socket.AF_INET6

    class Page(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h1>v6</h1>")

        def log_message(self, *args: object) -> None:
            pass

    try:
        server = Server6(("::1", 0), Page)
    except OSError:
        pytest.skip("IPv6 loopback not available")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = await _run(f"http://[::1]:{server.server_port}/", tmp_path, _LLM(DONE))
    finally:
        server.shutdown()
        server.server_close()
    assert result["outcome"] == "test_passed", result["evidence_summary"]
