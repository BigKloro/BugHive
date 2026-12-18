"""Console errors from the page under test are saved with secrets redacted."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from app.browser.agent import PlaywrightBrowserAgent
from app.browser.schemas import BrowserDecision, BrowserRunRequest


class _Page(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(
            b"<h1>app</h1><script>"
            b"console.error('GET /api?token=tok123 failed, Authorization: Bearer abc.def');"
            b"console.error('login failed for Hunter2pw');"
            b"</script>"
        )

    def log_message(self, *args: object) -> None:
        pass


class _LLM:
    def with_structured_output(self, _schema: type) -> _LLM:
        return self

    async def ainvoke(self, _messages: Any) -> BrowserDecision:
        return BrowserDecision(
            thought="t", action="finish", outcome="test_passed", evidence_summary="ok"
        )


async def test_console_errors_are_redacted(tmp_path: Path) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        agent = PlaywrightBrowserAgent(llm_factory=lambda **_: _LLM(), artifacts_dir=tmp_path)
        case = {"id": "1", "test_id": "T", "title": "t", "persona": "x",
                "navigation_goal": "open page", "expected_observable_assertion": "page open"}
        req = BrowserRunRequest.from_test_case(
            case, start_url=f"http://127.0.0.1:{server.server_port}/", extra_allowed_hosts=[],
            login_username="u", login_password="Hunter2pw",
        )
        result = [ev async for ev in agent.stream_run(req)][-1]["data"]
    finally:
        server.shutdown()
        server.server_close()
    errors = " ".join(result["console_errors"])
    assert "token=[REDACTED]" in errors
    assert "Bearer [REDACTED]" in errors
    for secret in ("tok123", "abc.def", "Hunter2pw"):
        assert secret not in errors
