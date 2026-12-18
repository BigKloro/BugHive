"""Unified local subscription CLI chat model supporting `claude_code` and `agy`.

Never calls paid vendor APIs: shells out cleanly to locally authenticated `claude -p`
or `agy -p` with `--output-format json` and `--json-schema` for structured outputs.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from app.core.config import (
    CLIProvider,
    ModelPairingConfig,
    ModelRole,
    Settings,
    get_settings,
)
from app.core.usage import record_cli_output

CLI_TIMEOUT_S = 240
_SYSTEM_PROMPT = "Follow the instructions in the user message exactly. Reply only with what is asked."

_STRIPPED_API_KEYS = frozenset(
    {
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENAI_API_KEY",
    }
)


# agy is an agent CLI: by default it reads files anywhere, writes files, runs commands,
# searches the web and calls MCP servers. Prompts carry untrusted page and document text,
# so each call runs as a custom agent whose only tool is `finish` (agy returns --json-schema
# output through it), plus deny rules for anything that agent still gets (MCP calls) or
# that a future agy version might add back.
_AGY_AGENT = "bughive-llm"
_AGY_AGENT_FILE = f"""---
name: {_AGY_AGENT}
description: Text-only model for BugHive. Only the finish tool (needed for --json-schema).
mainAgent: true
subagent: false
tools: [finish]
---
{_SYSTEM_PROMPT}
"""
_AGY_SETTINGS = json.dumps(
    {
        "permissions": {
            "deny": [
                "command(*)",
                "read_file(*)",
                "write_file(*)",
                "edit_file(*)",
                "mcp(*)",
                "url(*)",
            ]
        }
    }
)


def _flatten_messages(messages: Any) -> str:
    """Flatten LangChain messages (or plain string) into a single prompt string."""
    if isinstance(messages, str):
        return messages
    parts: list[str] = []
    for msg in messages:
        if isinstance(msg, BaseMessage):
            label = "INSTRUCTIONS" if isinstance(msg, SystemMessage) else msg.type.upper()
            parts.append(f"## {label}\n{msg.content}")
        else:
            parts.append(f"## {str(msg[0]).upper()}\n{msg[1]}")
    return "\n\n".join(parts)


def _subscription_env() -> dict[str, str]:
    """Return environment with API keys stripped so CLIs stay on local subscription auth."""
    return {k: v for k, v in os.environ.items() if k not in _STRIPPED_API_KEYS}


def _build_claude_args(model: str, schema: dict[str, Any] | None) -> list[str]:
    exe = shutil.which("claude")
    if exe is None:
        raise RuntimeError("Provider 'claude_code' requires the `claude` CLI on PATH, logged in.")
    model, _, effort = model.partition(":")  # "sonnet:high" -> --model sonnet --effort high
    args = [
        exe,
        "-p",
        "--model",
        model,
        *(["--effort", effort] if effort else []),
        "--output-format",
        "json",
        "--system-prompt",
        _SYSTEM_PROMPT,
        "--tools",
        "",
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--no-session-persistence",
    ]
    if schema is not None:
        args += ["--json-schema", json.dumps(schema)]
    return args


def _build_agy_args(
    prompt: str,
    model: str,
    schema_path: Path | None,
) -> list[str]:
    exe = shutil.which("agy")
    if exe is None:
        raise RuntimeError("Provider 'agy' requires the `agy` CLI on PATH, logged in.")
    args = [
        exe,
        "--model",
        model,
        "--output-format",
        "json",
        "--disable-slash-commands",
        "--agent",
        _AGY_AGENT,
        "--settings",
        _AGY_SETTINGS,
    ]
    if schema_path is not None:
        args += ["--json-schema", str(schema_path)]
    args += ["-p", prompt]
    return args


def _log_usage(out: dict[str, Any], model: str) -> None:
    """Opt-in: append one JSONL line per CLI call to $BUGHIVE_USAGE_LOG (token / cost accounting)."""
    path = os.getenv("BUGHIVE_USAGE_LOG")
    if not path:
        return
    line = {
        "ts": time.time(),
        "model": model,
        "usage": out.get("usage") or {},
        "total_cost_usd": out.get("total_cost_usd"),
        "duration_ms": out.get("duration_ms"),
    }
    with contextlib.suppress(OSError), open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")


def _parse_claude_output(stdout: bytes, structured: bool, model: str = "") -> Any:
    raw_text = stdout.decode("utf-8", errors="replace").strip()
    out = json.loads(raw_text)
    _log_usage(out, model)
    record_cli_output(out)
    if out.get("is_error"):
        raise RuntimeError(f"claude -p failed: {str(out.get('result'))[:300]}")
    if structured:
        if "structured_output" in out and out["structured_output"] is not None:
            return out["structured_output"]
        return json.loads(str(out.get("result", "{}")))
    return str(out.get("result", ""))


def _prepare_agy_workspace(tmp_dir: Path, schema: dict[str, Any] | None) -> Path | None:
    """Write the tool-less agent definition (and schema) into agy's per-call workspace."""
    agents_dir = tmp_dir / ".agents" / "agents"
    agents_dir.mkdir(parents=True)
    (agents_dir / f"{_AGY_AGENT}.md").write_text(_AGY_AGENT_FILE, encoding="utf-8")
    if schema is None:
        return None
    schema_path = tmp_dir / "schema.json"
    schema_path.write_text(json.dumps(schema), encoding="utf-8")
    return schema_path


def _parse_agy_output(stdout: bytes, structured: bool) -> Any:
    raw_text = stdout.decode("utf-8", errors="replace").strip()
    if not raw_text:
        raise RuntimeError("agy -p returned empty stdout.")
    out = json.loads(raw_text)
    record_cli_output({"usage": out.get("usage") or {}})  # agy: calls counted; tokens if it reports them
    status = str(out.get("status", "")).upper()
    if status and status != "SUCCESS":
        raise RuntimeError(f"agy -p failed ({status}): {str(out.get('response') or out)[:300]}")
    if structured:
        if "structured_output" in out and out["structured_output"] is not None:
            return out["structured_output"]
        resp_text = str(out.get("response", "")).strip()
        if resp_text.startswith("```"):
            lines = resp_text.splitlines()
            if len(lines) >= 3:
                resp_text = "\n".join(lines[1:-1]).strip()
        return json.loads(resp_text)
    return str(out.get("response", ""))


def run_cli(
    provider: CLIProvider,
    prompt: str,
    model: str,
    schema: dict[str, Any] | None = None,
) -> Any:
    """Execute a synchronous local CLI prompt via `claude -p` or `agy -p`."""
    if provider == "claude_code":
        args = _build_claude_args(model, schema)
        proc = subprocess.run(
            args,
            input=prompt.encode("utf-8"),
            capture_output=True,
            timeout=CLI_TIMEOUT_S,
            cwd=tempfile.gettempdir(),
            env=_subscription_env(),
            check=False,
        )
        if proc.returncode != 0 and not proc.stdout:
            raise RuntimeError(
                f"claude -p exit {proc.returncode}: {proc.stderr.decode(errors='replace')[:300]}"
            )
        return _parse_claude_output(proc.stdout, structured=schema is not None, model=model)

    with tempfile.TemporaryDirectory(prefix="bughive_agy_") as tmp_dir:
        schema_path = _prepare_agy_workspace(Path(tmp_dir), schema)
        args = _build_agy_args(prompt=prompt, model=model, schema_path=schema_path)
        proc = subprocess.run(
            args,
            capture_output=True,
            timeout=CLI_TIMEOUT_S,
            cwd=tmp_dir,
            env=_subscription_env(),
            check=False,
        )
        if proc.returncode != 0 and not proc.stdout:
            raise RuntimeError(
                f"agy -p exit {proc.returncode}: {proc.stderr.decode(errors='replace')[:300]}"
            )
        return _parse_agy_output(proc.stdout, structured=schema is not None)


async def arun_cli(
    provider: CLIProvider,
    prompt: str,
    model: str,
    schema: dict[str, Any] | None = None,
) -> Any:
    """Execute an async local CLI prompt via `claude -p` or `agy -p`."""
    if provider == "claude_code":
        args = _build_claude_args(model, schema)
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=tempfile.gettempdir(),
            env=_subscription_env(),
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(prompt.encode("utf-8")),
                CLI_TIMEOUT_S,
            )
        except TimeoutError:
            proc.kill()
            raise
        if proc.returncode != 0 and not stdout:
            raise RuntimeError(
                f"claude -p exit {proc.returncode}: {stderr.decode(errors='replace')[:300]}"
            )
        return _parse_claude_output(stdout, structured=schema is not None, model=model)

    with tempfile.TemporaryDirectory(prefix="bughive_agy_") as tmp_dir:
        schema_path = _prepare_agy_workspace(Path(tmp_dir), schema)
        args = _build_agy_args(prompt=prompt, model=model, schema_path=schema_path)
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=tmp_dir,
            env=_subscription_env(),
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), CLI_TIMEOUT_S)
        except TimeoutError:
            proc.kill()
            raise
        if proc.returncode != 0 and not stdout:
            raise RuntimeError(
                f"agy -p exit {proc.returncode}: {stderr.decode(errors='replace')[:300]}"
            )
        return _parse_agy_output(stdout, structured=schema is not None)


class LocalCLIChat(BaseChatModel):
    """LangChain chat model backed by local subscription CLIs (`claude -p` or `agy -p`)."""

    provider: CLIProvider = "claude_code"
    model: str = "sonnet"

    @property
    def _llm_type(self) -> str:
        return f"local_cli_{self.provider}"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: Any = None,
        run_manager: Any = None,
        **kw: Any,
    ) -> ChatResult:
        text = run_cli(self.provider, _flatten_messages(messages), self.model)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: Any = None,
        run_manager: Any = None,
        **kw: Any,
    ) -> ChatResult:
        text = await arun_cli(self.provider, _flatten_messages(messages), self.model)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])

    def with_structured_output(self, schema: Any, **kwargs: Any) -> RunnableLambda:
        is_model = isinstance(schema, type) and issubclass(schema, BaseModel)
        json_schema = schema.model_json_schema() if is_model else schema

        def _coerce(raw: Any) -> Any:
            return schema.model_validate(raw) if is_model else raw

        def _sync(msgs: Any) -> Any:
            raw = run_cli(self.provider, _flatten_messages(msgs), self.model, json_schema)
            return _coerce(raw)

        async def _async(msgs: Any) -> Any:
            raw = await arun_cli(self.provider, _flatten_messages(msgs), self.model, json_schema)
            return _coerce(raw)

        return RunnableLambda(_sync, afunc=_async)


def create_cli_model(
    role: ModelRole = "worker",
    pairing: ModelPairingConfig | None = None,
    settings: Settings | None = None,
) -> LocalCLIChat:
    """Instantiate a subscription-backed CLI chat model for the requested QA role."""
    cfg = settings or get_settings()
    active_pairing = pairing or cfg.default_model_pairing()
    return LocalCLIChat(
        provider=active_pairing.provider,
        model=active_pairing.model_for_role(role),
    )
