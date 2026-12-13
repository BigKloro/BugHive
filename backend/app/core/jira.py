"""Read-only Jira Cloud REST v3 issue importer with Atlassian Document Format (ADF) flattening."""

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.core.config import Settings, get_settings

_KEY_RE = re.compile(r"^([A-Z][A-Z0-9]+-\d+)$")
_BROWSE_RE = re.compile(r"/browse/([A-Za-z][A-Za-z0-9]+-\d+)(?:[/?#]|$)")


class JiraError(Exception):
    """Structured error raised when Jira import fails or is not configured."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def parse_key(raw: str) -> str:
    """Parse a Jira issue key from a bare key (`DEMO-101`) or browse URL."""
    cleaned = (raw or "").strip()
    if not cleaned:
        raise JiraError(400, "invalid_key", "Jira issue key or browse URL is required.")

    upper = cleaned.upper()
    if _KEY_RE.match(upper):
        return upper

    if "://" in cleaned or "/" in cleaned:
        parsed = urlparse(cleaned)
        browse_match = _BROWSE_RE.search(parsed.path)
        if browse_match:
            return browse_match.group(1).upper()
        selected = parse_qs(parsed.query).get("selectedIssue", [])
        if selected and _KEY_RE.match(selected[0].strip().upper()):
            return selected[0].strip().upper()

    raise JiraError(
        400,
        "invalid_key",
        "Invalid Jira issue key. Expected a key like DEMO-101 or a Jira /browse/DEMO-101 URL.",
    )


def _render_inline(node: Any) -> tuple[str, int]:
    """Flatten an inline ADF node to plain/Markdown text and count embedded media."""
    if not isinstance(node, dict):
        return "", 0

    ntype = node.get("type", "")
    attrs = node.get("attrs") or {}
    children = node.get("content") or []

    if ntype == "text":
        text = str(node.get("text", ""))
        for mark in node.get("marks") or []:
            if not isinstance(mark, dict):
                continue
            mtype = mark.get("type")
            if mtype == "code" and text and "`" not in text:
                text = f"`{text}`"
            elif mtype == "link":
                href = str((mark.get("attrs") or {}).get("href", "")).strip()
                if href and href not in text:
                    text = f"[{text}]({href})"
        return text, 0

    if ntype == "hardBreak":
        return "\n", 0
    if ntype in {"inlineCard", "blockCard"}:
        return str(attrs.get("url", "")), 0
    if ntype == "mention":
        mention_text = str(attrs.get("text") or "").strip()
        if mention_text:
            return mention_text, 0
        uid = str(attrs.get("id") or "user").strip()
        return f"@{uid}", 0
    if ntype == "emoji":
        return str(attrs.get("text") or attrs.get("shortName") or ""), 0
    if ntype in {"media", "mediaInline"}:
        return "", 1

    parts: list[str] = []
    media = 0
    for child in children:
        t, m = _render_inline(child)
        parts.append(t)
        media += m
    return "".join(parts), media


def _render_list(items: list[Any], *, ordered: bool, start: int = 1, indent: int = 0) -> tuple[str, int]:
    """Render a bulletList or orderedList with indentation for nested lists."""
    lines: list[str] = []
    media = 0
    prefix_pad = "  " * indent
    num = start
    for item in items:
        if not isinstance(item, dict):
            continue
        item_blocks: list[str] = []
        nested_lists: list[str] = []
        for child in item.get("content") or []:
            if not isinstance(child, dict):
                continue
            ctype = child.get("type", "")
            if ctype in {"bulletList", "orderedList"}:
                nested_text, m = _render_list(
                    child.get("content") or [],
                    ordered=(ctype == "orderedList"),
                    start=int((child.get("attrs") or {}).get("order", 1) or 1),
                    indent=indent + 1,
                )
                if nested_text:
                    nested_lists.append(nested_text)
                media += m
            else:
                bt, m = _render_block(child, indent=indent)
                if bt:
                    item_blocks.append(bt)
                media += m

        bullet = f"{num}." if ordered else "-"
        if ordered:
            num += 1
        head = " ".join(part.strip() for part in item_blocks if part.strip())
        if head:
            lines.append(f"{prefix_pad}{bullet} {head}")
        elif not nested_lists:
            lines.append(f"{prefix_pad}{bullet}")
        lines.extend(nested_lists)
    return "\n".join(lines), media


def _render_table(node: dict[str, Any]) -> tuple[str, int]:
    """Render an ADF table node as a Markdown pipe table."""
    rows: list[list[str]] = []
    media = 0
    for row_node in node.get("content") or []:
        if not isinstance(row_node, dict) or row_node.get("type") != "tableRow":
            continue
        cells: list[str] = []
        for cell_node in row_node.get("content") or []:
            if not isinstance(cell_node, dict):
                continue
            cell_parts: list[str] = []
            for block in cell_node.get("content") or []:
                bt, m = _render_block(block)
                if bt:
                    cell_parts.append(bt.replace("\n", " "))
                media += m
            cell_text = " ".join(cell_parts).strip().replace("|", "\\|")
            cells.append(cell_text)
        if cells:
            rows.append(cells)

    if not rows:
        return "", media
    col_count = max(len(r) for r in rows)
    normalized = [r + [""] * (col_count - len(r)) for r in rows]
    lines = ["| " + " | ".join(normalized[0]) + " |"]
    lines.append("| " + " | ".join(["---"] * col_count) + " |")
    for r in normalized[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines), media


def _render_block(node: Any, *, indent: int = 0) -> tuple[str, int]:
    """Flatten a block-level ADF node and return (text, media_count)."""
    if not isinstance(node, dict):
        return "", 0

    ntype = node.get("type", "")
    attrs = node.get("attrs") or {}
    children = node.get("content") or []

    if ntype == "heading":
        level = max(1, min(6, int(attrs.get("level", 2) or 2)))
        text, media = _render_inline({"content": children})
        text = text.strip()
        return (f"{'#' * level} {text}" if text else ""), media

    if ntype == "paragraph":
        text, media = _render_inline({"content": children})
        return text.strip(), media

    if ntype == "bulletList":
        return _render_list(children, ordered=False, indent=indent)

    if ntype == "orderedList":
        start = int(attrs.get("order", 1) or 1)
        return _render_list(children, ordered=True, start=start, indent=indent)

    if ntype == "table":
        return _render_table(node)

    if ntype == "codeBlock":
        lang = str(attrs.get("language") or "").strip()
        code, media = _render_inline({"content": children})
        return f"```{lang}\n{code.rstrip()}\n```", media

    if ntype == "blockquote":
        blocks: list[str] = []
        media = 0
        for child in children:
            bt, m = _render_block(child)
            if bt:
                blocks.append("\n".join(f"> {line}" for line in bt.splitlines()))
            media += m
        return "\n".join(blocks), media

    if ntype == "rule":
        return "---", 0

    if ntype in {"inlineCard", "blockCard"}:
        return str(attrs.get("url", "")).strip(), 0

    if ntype in {"media", "mediaInline"}:
        return "", 1

    # Fallback recursion for doc, panel, mediaSingle, mediaGroup, or unknown ADF nodes.
    blocks = []
    media = 0
    for child in children:
        bt, m = _render_block(child, indent=indent)
        if bt:
            blocks.append(bt)
        media += m
    if not blocks and "text" in node:
        return str(node["text"]).strip(), media
    return "\n\n".join(blocks), media


def adf_to_text(node: Any) -> tuple[str, int]:
    """Flatten Atlassian Document Format JSON into Markdown/text and count leaf media nodes."""
    text, media_count = _render_block(node)
    cleaned = re.sub(r"\n{3,}", "\n\n", text).strip()
    return cleaned, media_count


def fetch_issue(raw_key: str, settings: Settings | None = None) -> dict[str, Any]:
    """Fetch a Jira issue summary and description (read-only) and flatten to Markdown."""
    cfg = settings or get_settings()
    if not cfg.jira_enabled:
        raise JiraError(
            501,
            "jira_not_configured",
            "Jira integration is not configured. Set JIRA_BASE_URL, JIRA_EMAIL, and JIRA_API_TOKEN.",
        )

    key = parse_key(raw_key)
    base_url = cfg.jira_base_url.strip().rstrip("/")
    parsed_base = urlparse(base_url)
    if parsed_base.scheme not in {"http", "https"} or not parsed_base.netloc:
        raise JiraError(502, "jira_invalid_config", "JIRA_BASE_URL must be a valid http(s) URL.")

    credentials = f"{cfg.jira_email.strip()}:{cfg.jira_api_token.strip()}".encode()
    auth_header = "Basic " + base64.b64encode(credentials).decode("ascii")
    url = f"{base_url}/rest/api/3/issue/{key}?fields=summary,description"
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/json",
            "Authorization": auth_header,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise JiraError(404, "jira_not_found", f"Jira issue {key} was not found.") from exc
        if exc.code in {401, 403}:
            raise JiraError(
                502, "jira_auth_failed", f"Jira authentication failed (HTTP {exc.code})."
            ) from exc
        raise JiraError(
            502, "jira_upstream_error", f"Jira API request failed with HTTP {exc.code}."
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise JiraError(
            502, "jira_network_error", f"Failed to fetch Jira issue {key}: {exc}"
        ) from exc

    fields = payload.get("fields") or {}
    summary = str(fields.get("summary") or key).strip()
    description = fields.get("description")

    if isinstance(description, dict):
        text, media_count = adf_to_text(description)
    elif isinstance(description, str):
        text, media_count = description.strip(), 0
    else:
        text, media_count = "", 0

    warnings: list[str] = []
    if not text:
        warnings.append(
            f"Jira issue {key} has an empty description; add acceptance criteria manually."
        )
    if media_count > 0:
        warnings.append(
            f"Jira issue {key} includes {media_count} embedded media/attachment item(s) omitted from text import."
        )

    markdown_spec = f"# {key} {summary}\n\n{text}".strip()
    return {
        "story_key": key,
        "story_title": summary,
        "story_url": f"{base_url}/browse/{key}",
        "markdown_spec": markdown_spec,
        "warnings": warnings,
    }
