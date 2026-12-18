"""Step history shows the option a select chose and what the model noted at that step."""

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
            b"<select data-test='sort'><option value='az'>Name (A to Z)</option>"
            b"<option value='lohi'>Price (low to high)</option></select>"
        )

    def log_message(self, *args: object) -> None:
        pass


class _LLM:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def with_structured_output(self, _schema: type) -> _LLM:
        return self

    async def ainvoke(self, messages: Any) -> BrowserDecision:
        self.prompts.append("\n".join(str(getattr(m, "content", m)) for m in messages))
        if len(self.prompts) == 1:
            return BrowserDecision(
                thought="t", action="select", element_id=1, text_value="lohi", outcome="in_progress",
                goal_progress="low-high verified: 7.99 first",
            )
        return BrowserDecision(thought="t", action="finish", outcome="test_passed", evidence_summary="ok")


async def test_select_step_shows_chosen_option(tmp_path: Path) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    llm = _LLM()
    try:
        agent = PlaywrightBrowserAgent(llm_factory=lambda **_: llm, artifacts_dir=tmp_path)
        case = {"id": "1", "test_id": "T", "title": "t", "persona": "x",
                "navigation_goal": "sort by price", "expected_observable_assertion": "sorted"}
        req = BrowserRunRequest.from_test_case(
            case, start_url=f"http://127.0.0.1:{server.server_port}/", extra_allowed_hosts=[]
        )
        result = [ev async for ev in agent.stream_run(req)][-1]["data"]
    finally:
        server.shutdown()
        server.server_close()
    assert result["outcome"] == "test_passed"
    step1 = next(line for line in llm.prompts[1].splitlines() if line.startswith("Step 1:"))
    assert "'Price (low to high)' (value 'lohi')" in step1
    assert "Name (A to Z)" not in step1
    assert "noted: low-high verified: 7.99 first" in step1  # earlier findings stay visible
