"""Milestone 2C: type_text, upload_file + fixtures API, ignore_https_errors, full-page screenshots."""

from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import BaseMessage
from playwright.async_api import Browser

from app.browser.agent import PlaywrightBrowserAgent, resolve_fixture_path
from app.browser.schemas import BrowserDecision, BrowserRunRequest
from app.core.db import SitDatabase
from app.main import app, get_artifacts_dir, get_db, sanitize_fixture_name

PAGE = """<!doctype html><html><body>
<h1>Form</h1>
<input id="city" placeholder="City">
<button id="btn-save" disabled>Save</button>
<p id="typed"></p>
<label for="doc">Upload document</label>
<input id="doc" type="file" style="display:none">
<p id="picked"></p>
<script>
let keys = 0;
document.getElementById('city').addEventListener('keydown', () => {
  keys += 1;
  document.getElementById('btn-save').disabled = keys < 3;
  document.getElementById('typed').textContent = 'keys:' + keys;
});
document.getElementById('doc').addEventListener('change', (e) => {
  document.getElementById('picked').textContent = 'Picked ' + e.target.files[0].name;
});
</script></body></html>"""


@pytest.fixture(scope="module")
def form_app() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            raw = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/form"
    server.shutdown()
    server.server_close()


class _FakeLLM:
    def __init__(self, script: Callable[[str, int], BrowserDecision]) -> None:
        self._script = script
        self.prompts: list[str] = []

    def factory(self, role: str = "browser", pairing: Any = None) -> _FakeLLM:
        return self

    def with_structured_output(self, schema: type) -> _FakeLLM:
        return self

    async def ainvoke(self, messages: list[BaseMessage]) -> BrowserDecision:
        prompt = str(messages[-1].content)
        self.prompts.append(prompt)
        return self._script(prompt, len(self.prompts))


def _eid(prompt: str, dom_id: str) -> int:
    match = re.search(rf"\[(\d+)\] <\w+[^>]*id={dom_id}\b", prompt)
    assert match, f"{dom_id} not in prompt"
    return int(match.group(1))


def _req(url: str, **kw: Any) -> BrowserRunRequest:
    return BrowserRunRequest(
        test_id="TC-SPA",
        navigation_goal="Fill the form and upload",
        expected_observable_assertion="Saved and picked",
        start_url=url,
        save_screenshots=False,
        **kw,
    )


async def test_type_text_enables_keystroke_gated_button(form_app: str, tmp_path: Path) -> None:
    def script(prompt: str, step: int) -> BrowserDecision:
        if step == 1:
            return BrowserDecision(thought="type", action="type_text", element_id=_eid(prompt, "city"), text_value="Jakarta")
        return BrowserDecision(
            thought="check",
            action="finish",
            outcome="bug_detected" if "disabled" in next(ln for ln in prompt.splitlines() if "id=btn-save" in ln) else "test_passed",
            evidence_summary="Save enabled after real keystrokes.",
        )

    llm = _FakeLLM(script)
    result = await PlaywrightBrowserAgent(llm_factory=llm.factory, artifacts_dir=tmp_path).run(_req(form_app))
    assert result.outcome == "test_passed", result.evidence_summary
    btn_line = next(line for line in llm.prompts[1].splitlines() if "id=btn-save" in line)
    assert "disabled" not in btn_line


async def test_upload_file_uses_staged_fixture_and_rejects_traversal(form_app: str, tmp_path: Path) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    (fixtures / "invoice.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("nope", encoding="utf-8")

    assert resolve_fixture_path(str(fixtures), "invoice.csv") == (fixtures / "invoice.csv").resolve()
    for bad in ("../secret.txt", "..\\secret.txt", "/etc/passwd", "..", "", "missing.csv"):
        assert resolve_fixture_path(str(fixtures), bad) is None

    def script(prompt: str, step: int) -> BrowserDecision:
        if step == 1:
            return BrowserDecision(thought="bad", action="upload_file", element_id=_eid(prompt, "doc"), text_value="../secret.txt")
        if step == 2:
            return BrowserDecision(thought="good", action="upload_file", element_id=_eid(prompt, "doc"), text_value="invoice.csv")
        return BrowserDecision(
            thought="check",
            action="finish",
            outcome="test_passed" if "Picked invoice.csv" in prompt else "bug_detected",
            evidence_summary="File attached.",
        )

    llm = _FakeLLM(script)
    result = await PlaywrightBrowserAgent(llm_factory=llm.factory, artifacts_dir=tmp_path).run(
        _req(form_app, fixtures_dir=str(fixtures))
    )
    assert result.outcome == "test_passed", result.evidence_summary
    assert "Upload Fixtures: invoice.csv" in llm.prompts[0]
    assert str(fixtures) not in "".join(llm.prompts)  # host path never reaches the LLM
    assert result.trajectory[0].warning and "Unknown upload fixture" in result.trajectory[0].warning
    assert "fixtures_dir" not in result.model_dump_json()


async def test_ignore_https_errors_and_full_page_reach_browser(
    form_app: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}
    original = Browser.new_context

    async def spy(self: Browser, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return await original(self, **kwargs)

    monkeypatch.setattr(Browser, "new_context", spy)

    def script(prompt: str, step: int) -> BrowserDecision:
        return BrowserDecision(thought="done", action="finish", outcome="test_passed", evidence_summary="Form shown.")

    llm = _FakeLLM(script)
    req = _req(form_app, ignore_https_errors=True, full_page_screenshots=True).model_copy(update={"save_screenshots": True})
    result = await PlaywrightBrowserAgent(llm_factory=llm.factory, artifacts_dir=tmp_path).run(req)
    assert seen.get("ignore_https_errors") is True
    from app.core.config import get_settings

    assert result.final_screenshot_path
    assert (get_settings().project_root / result.final_screenshot_path).exists()


def test_sanitize_fixture_name() -> None:
    assert sanitize_fixture_name("../../etc/passwd") == "passwd"
    assert sanitize_fixture_name("C:\\x\\My File (1).xlsx") == "My_File_1_.xlsx"
    assert sanitize_fixture_name("..") == ""
    assert sanitize_fixture_name(".env") == "env"


def test_fixtures_api_upload_list_delete(tmp_path: Path) -> None:
    db = SitDatabase(tmp_path / "t.sqlite")
    asyncio.run(db.init())
    artifacts = tmp_path / "artifacts"
    app.dependency_overrides = {get_db: lambda: db, get_artifacts_dir: lambda: artifacts}
    try:
        client = TestClient(app, base_url="http://localhost")
        rid = client.post("/api/runs", json={"title": "Fx", "target_url": "https://example.com"}).json()["id"]
        res = client.post(f"/api/runs/{rid}/fixtures", files={"file": ("../evil name.csv", b"a,b\n")})
        assert res.status_code == 200 and res.json() == [{"name": "evil_name.csv", "size": 4}]
        assert (artifacts / rid / "fixtures" / "evil_name.csv").is_file()
        big = client.post(f"/api/runs/{rid}/fixtures", files={"file": ("big.bin", b"x" * (10 * 1024 * 1024 + 1))})
        assert big.status_code == 413
        assert client.delete(f"/api/runs/{rid}/fixtures/..%2Ft.sqlite").status_code == 404
        assert client.delete(f"/api/runs/{rid}/fixtures/evil_name.csv").json() == []
        assert client.get(f"/api/runs/{rid}/fixtures").json() == []
    finally:
        app.dependency_overrides = {}
