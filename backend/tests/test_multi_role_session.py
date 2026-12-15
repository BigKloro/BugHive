"""Milestone 2A: multi-role runtime credentials, reset_session, and session-collision detection."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from langchain_core.messages import BaseMessage

from app.browser.agent import PlaywrightBrowserAgent, match_role_credential
from app.browser.schemas import BrowserDecision, BrowserRunRequest, RoleCredential

MAKER_PW = "mk-s3cret-77"
CHECKER_PW = "ck-s3cret-88"

LOGIN_HTML = f"""<!doctype html><html><body>
<h1>Sign in</h1>
<input id="username" placeholder="Username">
<input id="password" type="password" placeholder="Password">
<button id="btn-login" onclick="go()">Sign in</button>
<p id="err"></p>
<script>
const ok = {{"maker1": "{MAKER_PW}", "checker2": "{CHECKER_PW}"}};
function go() {{
  const u = document.getElementById('username').value;
  const p = document.getElementById('password').value;
  if (ok[u] && ok[u] === p) {{ document.cookie = 'sess=' + u + '; path=/'; location.href = '/home'; }}
  else {{ document.getElementById('err').textContent = 'Invalid login'; }}
}}
</script></body></html>"""

HOME_HTML = """<!doctype html><html><body>
<script>
const m = document.cookie.match(/sess=([^;]+)/);
if (!m) location.replace('/login');
function out() { document.cookie = 'sess=; path=/; max-age=0'; location.href = '/login'; }
</script>
<h1 id="welcome"></h1>
<button id="btn-kick" onclick="out()">Refresh data</button>
<button id="btn-logout" onclick="out()">Log out</button>
<script>if (m) document.getElementById('welcome').textContent = 'Welcome ' + m[1];</script>
</body></html>"""


@pytest.fixture(scope="module")
def login_app() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            body = {"/login": LOGIN_HTML, "/home": HOME_HTML}.get(path)
            raw = (body or "not found").encode("utf-8")
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/login"
    server.shutdown()
    server.server_close()


Script = Callable[[str, int], BrowserDecision]


class _FakeLLM:
    def __init__(self, script: Script) -> None:
        self._script = script
        self.calls = 0
        self.prompts: list[str] = []

    def factory(self, role: str = "browser", pairing: Any = None) -> _FakeLLM:
        return self

    def with_structured_output(self, schema: type) -> _FakeLLM:
        return self

    async def ainvoke(self, messages: list[BaseMessage]) -> BrowserDecision:
        self.calls += 1
        prompt = str(messages[-1].content)
        self.prompts.append(prompt)
        return self._script(prompt, self.calls)


def _eid(prompt: str, dom_id: str) -> int:
    match = re.search(rf"\[(\d+)\] <\w+[^>]*id={dom_id}\b", prompt)
    assert match, f"{dom_id} not in prompt"
    return int(match.group(1))


def _act(action: str, prompt: str, dom_id: str, value: str | None = None) -> BrowserDecision:
    return BrowserDecision(thought=f"{action} {dom_id}", action=action, element_id=_eid(prompt, dom_id), text_value=value)


def test_match_role_credential_normalizes_persona() -> None:
    req = BrowserRunRequest(
        test_id="T",
        navigation_goal="Open the app",
        expected_observable_assertion="App visible",
        start_url="https://example.com",
        persona="Checker-User",
        role_credentials=[
            RoleCredential(role="maker", username="m", password="x"),
            RoleCredential(role="checker user", username="c", password="pw-zz-42"),
        ],
    )
    matched = match_role_credential(req)
    assert matched is not None and matched.username == "c"
    assert "pw-zz-42" not in req.model_dump_json()


async def test_role_switch_with_role_sentinel_passes_and_masks(login_app: str, tmp_path: Path) -> None:
    plan = [
        lambda p: _act("fill", p, "username", "maker1"),
        lambda p: _act("fill", p, "password", "__TEST_PASSWORD__"),
        lambda p: _act("click", p, "btn-login"),
        lambda p: _act("click", p, "btn-logout"),  # intentional logout: not a collision
        lambda p: _act("fill", p, "username", "checker2"),
        lambda p: _act("fill", p, "password", "__ROLE_PASSWORD:Checker__"),
        lambda p: _act("click", p, "btn-login"),
    ]

    def script(prompt: str, step: int) -> BrowserDecision:
        if step <= len(plan):
            return plan[step - 1](prompt)
        return BrowserDecision(
            thought="check",
            action="finish",
            outcome="test_passed" if "Welcome checker2" in prompt else "bug_detected",
            evidence_summary="Checker logged in after maker.",
        )

    llm = _FakeLLM(script)
    agent = PlaywrightBrowserAgent(llm_factory=llm.factory, artifacts_dir=tmp_path)
    result = await agent.run(
        BrowserRunRequest(
            test_id="TC-ROLE-01",
            persona="Maker",
            navigation_goal="Log in as maker, log out, log in as checker.",
            expected_observable_assertion="Welcome checker2",
            start_url=login_app,
            save_screenshots=False,
            role_credentials=[
                RoleCredential(role="maker", username="maker1", password=MAKER_PW),
                RoleCredential(role="checker", username="checker2", password=CHECKER_PW),
            ],
        )
    )

    assert result.outcome == "test_passed", result.evidence_summary
    assert "Role Logins: maker (username: maker1), checker (username: checker2)" in llm.prompts[0]
    assert "Available Login Username: maker1" in llm.prompts[0]
    dumped = result.model_dump_json() + "".join(llm.prompts)
    assert MAKER_PW not in dumped and CHECKER_PW not in dumped


async def test_double_unexpected_logout_blocks_as_session_collision(login_app: str, tmp_path: Path) -> None:
    login = [
        lambda p: _act("fill", p, "username", "maker1"),
        lambda p: _act("fill", p, "password", "__TEST_PASSWORD__"),
        lambda p: _act("click", p, "btn-login"),
        lambda p: _act("click", p, "btn-kick"),  # app drops the session
    ]
    plan = login + login

    def script(prompt: str, step: int) -> BrowserDecision:
        if step <= len(plan):
            return plan[step - 1](prompt)
        return BrowserDecision(thought="should not get here", action="finish", outcome="test_passed", evidence_summary="x")

    llm = _FakeLLM(script)
    agent = PlaywrightBrowserAgent(llm_factory=llm.factory, artifacts_dir=tmp_path)
    result = await agent.run(
        BrowserRunRequest(
            test_id="TC-ROLE-02",
            persona="maker",
            navigation_goal="Log in and view data.",
            expected_observable_assertion="Data visible",
            start_url=login_app,
            save_screenshots=False,
            role_credentials=[RoleCredential(role="maker", username="maker1", password=MAKER_PW)],
        )
    )

    assert result.outcome == "agent_blocked"
    assert result.failure_reason == "session_collision"
    assert result.blocker_action_needed and "separate test account" in result.blocker_action_needed
    assert llm.calls == len(plan)  # stopped right after the 2nd unexpected logout, no extra LLM calls
    assert "Session ended unexpectedly" in llm.prompts[4]  # warned once before the re-login


async def test_reset_session_clears_login(login_app: str, tmp_path: Path) -> None:
    plan = [
        lambda p: _act("fill", p, "username", "maker1"),
        lambda p: _act("fill", p, "password", "__TEST_PASSWORD__"),
        lambda p: _act("click", p, "btn-login"),
        lambda p: BrowserDecision(thought="switch account", action="reset_session"),
    ]

    def script(prompt: str, step: int) -> BrowserDecision:
        if step <= len(plan):
            return plan[step - 1](prompt)
        on_login = "id=password" in prompt
        return BrowserDecision(
            thought="check",
            action="finish",
            outcome="test_passed" if on_login else "bug_detected",
            evidence_summary="Back on login after reset.",
        )

    llm = _FakeLLM(script)
    agent = PlaywrightBrowserAgent(llm_factory=llm.factory, artifacts_dir=tmp_path)
    result = await agent.run(
        BrowserRunRequest(
            test_id="TC-ROLE-03",
            persona="maker",
            navigation_goal="Log in, then reset session.",
            expected_observable_assertion="Login page shown",
            start_url=login_app,
            save_screenshots=False,
            role_credentials=[RoleCredential(role="maker", username="maker1", password=MAKER_PW)],
        )
    )
    assert result.outcome == "test_passed", result.evidence_summary
    assert result.failure_reason is None
    assert "Session ended unexpectedly" not in "".join(llm.prompts)
