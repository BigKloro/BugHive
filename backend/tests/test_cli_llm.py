"""Offline tests for the local subscription CLI layer (claude -p / agy -p), no real CLI calls."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from app.core import cli_llm
from app.core.config import ModelPairingConfig, Settings


class Verdict(BaseModel):
    ok: bool
    note: str = ""


@pytest.fixture
def fake_which(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_llm.shutil, "which", lambda name: f"/bin/{name}")


def test_claude_args_include_schema_and_lock_down_tools(fake_which: None) -> None:
    schema = {"type": "object"}
    args = cli_llm._build_claude_args("opus", schema)
    assert args[:2] == ["/bin/claude", "-p"]
    assert args[args.index("--model") + 1] == "opus"
    assert args[args.index("--output-format") + 1] == "json"
    assert args[args.index("--tools") + 1] == ""
    assert "--no-session-persistence" in args
    assert json.loads(args[args.index("--json-schema") + 1]) == schema
    assert "--json-schema" not in cli_llm._build_claude_args("opus", None)
    assert "--effort" not in args


def test_claude_model_effort_suffix_becomes_effort_flag(fake_which: None) -> None:
    args = cli_llm._build_claude_args("sonnet:xhigh", None)
    assert args[args.index("--model") + 1] == "sonnet"
    assert args[args.index("--effort") + 1] == "xhigh"


def test_agy_args_put_prompt_last(fake_which: None) -> None:
    args = cli_llm._build_agy_args("do it", "gemini-x", Path("s.json"))
    assert args[0] == "/bin/agy"
    assert args[-2:] == ["-p", "do it"]
    assert args[args.index("--json-schema") + 1] == "s.json"
    assert "--disable-slash-commands" in args
    assert "--json-schema" not in cli_llm._build_agy_args("hi", "m", None)


def test_agy_runs_without_tools(fake_which: None, tmp_path: Path) -> None:
    args = cli_llm._build_agy_args("p", "m", None)
    assert args[args.index("--agent") + 1] == "bughive-llm"
    deny = json.loads(args[args.index("--settings") + 1])["permissions"]["deny"]
    assert {"command(*)", "read_file(*)", "write_file(*)", "mcp(*)"} <= set(deny)
    assert cli_llm._prepare_agy_workspace(tmp_path, None) is None
    agent = (tmp_path / ".agents" / "agents" / "bughive-llm.md").read_text(encoding="utf-8")
    assert "name: bughive-llm\n" in agent
    assert "tools: [finish]\n" in agent


def test_missing_cli_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_llm.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="claude"):
        cli_llm._build_claude_args("sonnet", None)
    with pytest.raises(RuntimeError, match="agy"):
        cli_llm._build_agy_args("p", "m", None)


def test_parse_claude_output() -> None:
    assert cli_llm._parse_claude_output(b'{"result": "hello"}', structured=False) == "hello"
    structured = json.dumps({"result": "", "structured_output": {"ok": True}}).encode()
    assert cli_llm._parse_claude_output(structured, structured=True) == {"ok": True}
    in_result = json.dumps({"result": '{"ok": false}'}).encode()
    assert cli_llm._parse_claude_output(in_result, structured=True) == {"ok": False}
    with pytest.raises(RuntimeError, match="claude -p failed"):
        cli_llm._parse_claude_output(b'{"is_error": true, "result": "boom"}', structured=False)


def test_parse_agy_output() -> None:
    ok = json.dumps({"status": "SUCCESS", "structured_output": {"ok": True}}).encode()
    assert cli_llm._parse_agy_output(ok, structured=True) == {"ok": True}
    fenced = json.dumps({"status": "SUCCESS", "response": '```json\n{"ok": true}\n```'}).encode()
    assert cli_llm._parse_agy_output(fenced, structured=True) == {"ok": True}
    assert cli_llm._parse_agy_output(b'{"status": "SUCCESS", "response": "hi"}', structured=False) == "hi"
    with pytest.raises(RuntimeError, match="ERROR"):
        cli_llm._parse_agy_output(b'{"status": "ERROR", "response": "quota"}', structured=False)
    with pytest.raises(RuntimeError, match="empty"):
        cli_llm._parse_agy_output(b"  ", structured=False)


def test_subscription_env_strips_api_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("BUGHIVE_KEEP", "1")
    env = cli_llm._subscription_env()
    assert not set(env) & cli_llm._STRIPPED_API_KEYS
    assert env["BUGHIVE_KEEP"] == "1"


def test_run_cli_claude_pipes_prompt_on_stdin(
    fake_which: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    seen: dict[str, Any] = {}

    def fake_run(args: list[str], **kw: Any) -> SimpleNamespace:
        seen.update(args=args, **kw)
        return SimpleNamespace(returncode=0, stdout=b'{"structured_output": {"ok": true}}', stderr=b"")

    monkeypatch.setattr(cli_llm.subprocess, "run", fake_run)
    out = cli_llm.run_cli("claude_code", "PROMPT", "sonnet", {"type": "object"})
    assert out == {"ok": True}
    assert seen["input"] == b"PROMPT"
    assert "PROMPT" not in seen["args"]
    assert "ANTHROPIC_API_KEY" not in seen["env"]


def test_run_cli_agy_writes_schema_file(fake_which: None, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run(args: list[str], **kw: Any) -> SimpleNamespace:
        schema_path = Path(args[args.index("--json-schema") + 1])
        seen["schema"] = json.loads(schema_path.read_text(encoding="utf-8"))
        seen["args"] = args
        return SimpleNamespace(
            returncode=0, stdout=b'{"status": "SUCCESS", "structured_output": {"ok": true}}', stderr=b""
        )

    monkeypatch.setattr(cli_llm.subprocess, "run", fake_run)
    assert cli_llm.run_cli("agy", "PROMPT", "m", {"type": "object"}) == {"ok": True}
    assert seen["schema"] == {"type": "object"}
    assert seen["args"][-2:] == ["-p", "PROMPT"]


def test_run_cli_nonzero_exit_without_stdout_raises(
    fake_which: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        cli_llm.subprocess,
        "run",
        lambda args, **kw: SimpleNamespace(returncode=1, stdout=b"", stderr=b"not logged in"),
    )
    with pytest.raises(RuntimeError, match="not logged in"):
        cli_llm.run_cli("claude_code", "p", "sonnet")


async def test_arun_cli_and_structured_output(
    fake_which: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[tuple[str, ...], bytes | None]] = []

    class FakeProc:
        returncode = 0

        async def communicate(self, data: bytes | None = None) -> tuple[bytes, bytes]:
            calls[-1] = (calls[-1][0], data)
            return b'{"result": "", "structured_output": {"ok": true, "note": "fine"}}', b""

    async def fake_exec(*args: str, **kw: Any) -> FakeProc:
        calls.append((args, None))
        return FakeProc()

    monkeypatch.setattr(cli_llm.asyncio, "create_subprocess_exec", fake_exec)
    chat = cli_llm.LocalCLIChat(provider="claude_code", model="haiku")
    result = await chat.with_structured_output(Verdict).ainvoke(
        [SystemMessage(content="rules"), HumanMessage(content="check")]
    )
    assert result == Verdict(ok=True, note="fine")
    args, stdin = calls[0]
    assert args[args.index("--model") + 1] == "haiku"
    assert stdin is not None and b"## INSTRUCTIONS\nrules" in stdin and b"## HUMAN\ncheck" in stdin


def test_create_cli_model_uses_role_pairing() -> None:
    pairing = ModelPairingConfig(provider="agy", worker_model="w", reviewer_model="r", signoff_model="s")
    assert cli_llm.create_cli_model("reviewer", pairing).model == "r"
    chat = cli_llm.create_cli_model("signoff", pairing)
    assert (chat.provider, chat.model) == ("agy", "s")
    default = cli_llm.create_cli_model("browser", settings=Settings(_env_file=None, browser_model="b"))
    assert (default.provider, default.model) == ("claude_code", "b")

