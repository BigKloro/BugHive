"""Offline unit tests for read-only Jira Cloud importer and ADF flattening."""

from __future__ import annotations

import io
import json
import urllib.error
from typing import Any, Self
from unittest.mock import patch

import pytest

from app.core.config import Settings
from app.core.jira import JiraError, adf_to_text, fetch_issue, parse_key


def _configured_settings() -> Settings:
    return Settings(
        _env_file=None,
        jira_base_url="https://example.atlassian.net",
        jira_email="qa@example.com",
        jira_api_token="synthetic-token",
    )


def test_parse_key_accepts_bare_keys_and_urls() -> None:
    assert parse_key("DEMO-101") == "DEMO-101"
    assert parse_key("demo-42") == "DEMO-42"
    assert parse_key("https://example.atlassian.net/browse/DEMO-101") == "DEMO-101"
    assert (
        parse_key("https://example.atlassian.net/jira/software/projects/DEMO/boards/1?selectedIssue=QA2-99")
        == "QA2-99"
    )

    for bad in ("", "   ", "invalid", "123-45", "https://example.atlassian.net/projects/DEMO"):
        with pytest.raises(JiraError) as exc_info:
            parse_key(bad)
        assert exc_info.value.status_code == 400


def test_adf_to_text_flattens_blocks_and_counts_media() -> None:
    adf = {
        "type": "doc",
        "version": 1,
        "content": [
            {
                "type": "heading",
                "attrs": {"level": 2},
                "content": [{"type": "text", "text": "Acceptance Criteria"}],
            },
            {
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": "User signs in with "},
                    {"type": "text", "text": "standard_user", "marks": [{"type": "code"}]},
                    {"type": "text", "text": " via "},
                    {"type": "mention", "attrs": {"text": "@qa-lead"}},
                    {"type": "emoji", "attrs": {"shortName": ":check:"}},
                    {"type": "inlineCard", "attrs": {"url": "https://example.com/spec"}},
                ],
            },
            {
                "type": "bulletList",
                "content": [
                    {
                        "type": "listItem",
                        "content": [
                            {"type": "paragraph", "content": [{"type": "text", "text": "Cart opens"}]},
                            {
                                "type": "orderedList",
                                "content": [
                                    {
                                        "type": "listItem",
                                        "content": [
                                            {"type": "paragraph", "content": [{"type": "text", "text": "Verify total"}]}
                                        ],
                                    }
                                ],
                            },
                        ],
                    }
                ],
            },
            {
                "type": "table",
                "content": [
                    {
                        "type": "tableRow",
                        "content": [
                            {"type": "tableHeader", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Field"}]}]},
                            {"type": "tableHeader", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Rule"}]}]},
                        ],
                    },
                    {
                        "type": "tableRow",
                        "content": [
                            {"type": "tableCell", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Tax"}]}]},
                            {"type": "tableCell", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "8%"}]}]},
                        ],
                    },
                ],
            },
            {
                "type": "codeBlock",
                "attrs": {"language": "json"},
                "content": [{"type": "text", "text": '{"ok": true}'}],
            },
            {"type": "blockCard", "attrs": {"url": "https://example.com/epic"}},
            {
                "type": "customUnknownPanel",
                "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": "Fallback child"}]},
                    {"type": "mediaInline", "attrs": {"id": "m1"}},
                ],
            },
            {
                "type": "mediaSingle",
                "content": [{"type": "media", "attrs": {"id": "m2"}}],
            },
        ],
    }

    text, media_count = adf_to_text(adf)
    assert media_count == 2
    assert "## Acceptance Criteria" in text
    assert "`standard_user`" in text
    assert "@qa-lead" in text
    assert "https://example.com/spec" in text
    assert "- Cart opens" in text
    assert "  1. Verify total" in text
    assert "| Field | Rule |" in text
    assert "| Tax | 8% |" in text
    assert "```json\n{\"ok\": true}\n```" in text
    assert "https://example.com/epic" in text
    assert "Fallback child" in text


def test_fetch_issue_unconfigured_returns_501() -> None:
    cfg = Settings(_env_file=None, jira_base_url="", jira_email="", jira_api_token="")
    with pytest.raises(JiraError) as exc_info:
        fetch_issue("DEMO-101", settings=cfg)
    assert exc_info.value.status_code == 501


class _FakeHttpResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None


def test_fetch_issue_success_and_warnings() -> None:
    cfg = _configured_settings()
    payload = {
        "key": "DEMO-101",
        "fields": {
            "summary": "SwagLabs Checkout Flow",
            "description": {
                "type": "doc",
                "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": "Items add to cart."}]},
                    {"type": "mediaSingle", "content": [{"type": "media", "attrs": {"id": "img-1"}}]},
                ],
            },
        },
    }
    with patch("urllib.request.urlopen", return_value=_FakeHttpResponse(payload)) as mock_open:
        res = fetch_issue("https://example.atlassian.net/browse/DEMO-101", settings=cfg)

    req = mock_open.call_args.args[0]
    assert req.full_url == "https://example.atlassian.net/rest/api/3/issue/DEMO-101?fields=summary,description"
    assert req.get_header("Authorization").startswith("Basic ")
    assert res["story_key"] == "DEMO-101"
    assert res["story_title"] == "SwagLabs Checkout Flow"
    assert res["story_url"] == "https://example.atlassian.net/browse/DEMO-101"
    assert res["markdown_spec"] == "# DEMO-101 SwagLabs Checkout Flow\n\nItems add to cart."
    assert any("media" in w.lower() for w in res["warnings"])


def test_fetch_issue_empty_description_and_error_codes() -> None:
    cfg = _configured_settings()
    empty_payload = {"key": "DEMO-102", "fields": {"summary": "Empty story", "description": None}}
    with patch("urllib.request.urlopen", return_value=_FakeHttpResponse(empty_payload)):
        res = fetch_issue("DEMO-102", settings=cfg)
    assert any("empty description" in w.lower() for w in res["warnings"])

    err_404 = urllib.error.HTTPError("https://example.atlassian.net", 404, "Not Found", {}, io.BytesIO())
    with patch("urllib.request.urlopen", side_effect=err_404):
        with pytest.raises(JiraError) as exc_404:
            fetch_issue("DEMO-404", settings=cfg)
        assert exc_404.value.status_code == 404

    err_401 = urllib.error.HTTPError("https://example.atlassian.net", 401, "Unauthorized", {}, io.BytesIO())
    with patch("urllib.request.urlopen", side_effect=err_401):
        with pytest.raises(JiraError) as exc_401:
            fetch_issue("DEMO-401", settings=cfg)
        assert exc_401.value.status_code == 502

    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("connection refused")):
        with pytest.raises(JiraError) as exc_net:
            fetch_issue("DEMO-500", settings=cfg)
        assert exc_net.value.status_code == 502
