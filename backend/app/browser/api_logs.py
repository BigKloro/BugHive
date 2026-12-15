"""Deep API log capture schemas, secret redaction, JSON path extraction, and deterministic assertions."""

from __future__ import annotations

import fnmatch
import json
import re
from collections.abc import Iterable, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urlparse

from pydantic import BaseModel, Field

from app.browser.guardrails import REDACTED_PASSWORD_TOKEN, mask_sensitive_text

MAX_API_LOGS = 50
MAX_EXCERPT_CHARS = 4096

ApiMethodFilter = Literal["ANY", "GET", "POST", "PUT", "PATCH", "DELETE"]
ApiJsonOperator = Literal["equals", "contains", "exists", "not_exists", "not_null"]

_TRUNCATION_SUFFIX = "... [truncated]"

_SENSITIVE_QUERY_TOKENS: tuple[str, ...] = (
    "token",
    "auth",
    "key",
    "secret",
    "password",
    "passwd",
    "pwd",
    "session",
    "cookie",
    "sig",
    "signature",
)

_SENSITIVE_BODY_KEYS: tuple[str, ...] = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "set-cookie",
    "set_cookie",
    "api_key",
    "apikey",
    "access_key",
    "private_key",
    "cvv",
    "cvc",
    "card_number",
    "cardnumber",
    "iban",
    "ssn",
)

_INLINE_AUTH_RE = re.compile(
    r"(?i)(\bauthorization\s*[:=]\s*(?:bearer|basic|token|digest|apikey)\s+)(?!\[REDACTED\])([^\s,;\"'<>]+)"
    r"|(\bauthorization\s*[:=]\s*)(?!(?:bearer|basic|token|digest|apikey)\b|\[REDACTED\])([^\s,;\"'<>]+)"
)
_INLINE_QUOTED_KV_RE = re.compile(
    r"(?i)([\"']?[A-Za-z0-9_-]*(?:password|passwd|pwd|secret|token|authorization|cookie|set[-_]cookie|"
    r"api[-_]?key|access[-_]?key|private[-_]?key|cvv|cvc|card[-_]?number|iban|ssn)[A-Za-z0-9_-]*[\"']?"
    r"\s*[:=]\s*)([\"'])(?:\\.|(?!\2).)*\2"
)
_INLINE_UNQUOTED_KV_RE = re.compile(
    r"(?i)(\b[A-Za-z0-9_-]*(?:password|passwd|pwd|secret|token|cookie|set[-_]cookie|"
    r"api[-_]?key|access[-_]?key|private[-_]?key|cvv|cvc|card[-_]?number|iban|ssn)[A-Za-z0-9_-]*"
    r"\s*[:=]\s*)(?!\[REDACTED\])([^\s&;,\"'<>]+)"
)
_INLINE_XML_TAG_RE = re.compile(
    r"(?i)(<([A-Za-z0-9_:-]*(?:password|passwd|pwd|secret|token|cvv|cvc|card[-_]?number|iban|ssn)[A-Za-z0-9_:-]*)>)"
    r"([^<]+)(</\2>)"
)


class ApiLogEntry(BaseModel):
    """Redacted HTTP API/document request-response log captured during a browser run."""

    step_number: int = 0
    method: str
    path: str
    status: int
    ok: bool
    duration_ms: float = 0.0
    resource_type: str = "fetch"
    content_type: str = ""
    request_excerpt: str | None = None
    response_excerpt: str | None = None
    timestamp: str = ""


class ApiCheckSpec(BaseModel):
    """Deterministic API assertion specification attached to a test case."""

    id: str = ""
    label: str = Field(..., min_length=1, max_length=200)
    method: ApiMethodFilter = "ANY"
    path_pattern: str = Field(..., min_length=1, max_length=300)
    expected_status: int | None = Field(default=None, ge=100, le=599)
    json_path: str | None = Field(default=None, max_length=200)
    operator: ApiJsonOperator = "equals"
    expected_value: str | None = None
    # Request fields, used only by execution_mode="api_only" (the check is sent, not just observed).
    headers: dict[str, str] = Field(default_factory=dict)
    query_params: dict[str, str] = Field(default_factory=dict)
    json_body: Any = None


class ApiCheckResult(BaseModel):
    """Deterministic evaluation result for a single API check against captured logs."""

    check_id: str
    label: str
    passed: bool
    matched_method: str | None = None
    matched_path: str | None = None
    matched_status: int | None = None
    matched_step: int | None = None
    expected_summary: str = ""
    actual_summary: str = ""
    error: str | None = None


def _normalize_secrets(secrets: Iterable[str]) -> tuple[str, ...]:
    cleaned = sorted({s for s in secrets if s}, key=len, reverse=True)
    return tuple(cleaned)


def _expand_url_secrets(secrets: tuple[str, ...]) -> tuple[str, ...]:
    expanded: list[str] = []
    for s in secrets:
        for candidate in (s, quote(s, safe=""), quote_plus(s)):
            if candidate and candidate not in expanded:
                expanded.append(candidate)
    expanded.sort(key=len, reverse=True)
    return tuple(expanded)


def _is_sensitive_query_key(key: str) -> bool:
    lower = key.strip().lower()
    return any(tok in lower for tok in _SENSITIVE_QUERY_TOKENS)


def _is_sensitive_body_key(key: str) -> bool:
    lower = key.strip().lower()
    normalized = lower.replace("-", "_")
    return any(tok in lower or tok in normalized for tok in _SENSITIVE_BODY_KEYS)


def _truncate_excerpt(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    if max_chars <= len(_TRUNCATION_SUFFIX):
        return text[:max_chars]
    return text[: max_chars - len(_TRUNCATION_SUFFIX)] + _TRUNCATION_SUFFIX


def _redact_inline_auth(text: str) -> str:
    return _INLINE_AUTH_RE.sub(
        lambda m: f"{m.group(1) or m.group(3)}{REDACTED_PASSWORD_TOKEN}",
        text,
    )


def _redact_json_value(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, dict):
        redacted_dict: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            safe_key = mask_sensitive_text(key_str, secrets=secrets)
            if _is_sensitive_body_key(key_str):
                redacted_dict[safe_key] = REDACTED_PASSWORD_TOKEN
            else:
                redacted_dict[safe_key] = _redact_json_value(v, secrets)
        return redacted_dict
    if isinstance(value, list):
        return [_redact_json_value(item, secrets) for item in value]
    if isinstance(value, str):
        return _redact_inline_auth(mask_sensitive_text(value, secrets=secrets))
    return value


def _redact_plain_text(text: str, secrets: tuple[str, ...]) -> str:
    masked = _redact_inline_auth(text)
    masked = _INLINE_QUOTED_KV_RE.sub(
        lambda m: f"{m.group(1)}{m.group(2)}{REDACTED_PASSWORD_TOKEN}{m.group(2)}",
        masked,
    )
    masked = _INLINE_UNQUOTED_KV_RE.sub(
        lambda m: f"{m.group(1)}{REDACTED_PASSWORD_TOKEN}",
        masked,
    )
    masked = _INLINE_XML_TAG_RE.sub(
        lambda m: f"{m.group(1)}{REDACTED_PASSWORD_TOKEN}{m.group(4)}",
        masked,
    )
    return mask_sensitive_text(masked, secrets=secrets)


def redact_url_path_and_query(url: str, *, secrets: Iterable[str] = ()) -> str:
    """Return path (and redacted query string, if present) with sensitive params and secrets masked."""
    secret_tuple = _normalize_secrets(secrets)
    url_secrets = _expand_url_secrets(secret_tuple)
    parsed = urlparse((url or "").strip())
    raw_path = parsed.path or "/"
    safe_path = mask_sensitive_text(raw_path, secrets=url_secrets)

    if not parsed.query:
        return safe_path

    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    redacted_pairs: list[tuple[str, str]] = []
    for k, v in pairs:
        safe_k = mask_sensitive_text(k, secrets=url_secrets)
        if _is_sensitive_query_key(k):
            safe_v = REDACTED_PASSWORD_TOKEN
        else:
            safe_v = mask_sensitive_text(v, secrets=url_secrets)
        redacted_pairs.append((safe_k, safe_v))

    safe_query = urlencode(redacted_pairs, safe="[]")
    return f"{safe_path}?{safe_query}" if safe_query else safe_path


def redact_payload_excerpt(
    raw: str | None,
    *,
    content_type: str = "",
    secrets: Iterable[str] = (),
    max_chars: int = MAX_EXCERPT_CHARS,
) -> str | None:
    """Redact sensitive fields/tokens from an HTTP request or response body and truncate safely."""
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    stripped = raw.strip()
    if not stripped:
        return None

    secret_tuple = _normalize_secrets(secrets)
    ct_lower = (content_type or "").lower()

    if "json" in ct_lower or stripped.startswith(("{", "[")):
        try:
            parsed = json.loads(stripped)
        except (json.JSONDecodeError, ValueError):
            pass
        else:
            redacted = _redact_json_value(parsed, secret_tuple)
            compact = json.dumps(redacted, separators=(",", ":"), ensure_ascii=False)
            return _truncate_excerpt(compact, max_chars)

    if "application/x-www-form-urlencoded" in ct_lower:
        pairs = parse_qsl(stripped, keep_blank_values=True)
        if pairs:
            redacted_pairs: list[tuple[str, str]] = []
            for k, v in pairs:
                safe_k = mask_sensitive_text(k, secrets=secret_tuple)
                if _is_sensitive_body_key(k):
                    safe_v = REDACTED_PASSWORD_TOKEN
                else:
                    safe_v = mask_sensitive_text(v, secrets=secret_tuple)
                redacted_pairs.append((safe_k, safe_v))
            encoded = urlencode(redacted_pairs, safe="[]")
            return _truncate_excerpt(encoded, max_chars)

    return _truncate_excerpt(_redact_plain_text(stripped, secret_tuple), max_chars)


def _tokenize_json_path(json_path: str) -> list[tuple[Literal["dot", "index", "key"], Any]] | None:
    s = (json_path or "").strip()
    if not s:
        return None
    if s == "$":
        return []
    if s.startswith("$."):
        s = s[2:]
    elif s.startswith("$["):
        s = s[1:]
    elif s.startswith("$"):
        return None

    if not s:
        return None

    tokens: list[tuple[Literal["dot", "index", "key"], Any]] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == ".":
            if i == 0 or i == n - 1 or s[i - 1] == "." or s[i + 1] == "[":
                return None
            i += 1
            continue
        if ch == "[":
            if i + 1 < n and s[i + 1] in ("'", '"'):
                quote_char = s[i + 1]
                j = i + 2
                buf: list[str] = []
                closed = False
                while j < n:
                    if s[j] == "\\" and j + 1 < n:
                        buf.append(s[j + 1])
                        j += 2
                        continue
                    if s[j] == quote_char:
                        closed = True
                        j += 1
                        break
                    buf.append(s[j])
                    j += 1
                if not closed:
                    return None
                while j < n and s[j].isspace():
                    j += 1
                if j >= n or s[j] != "]":
                    return None
                tokens.append(("key", "".join(buf)))
                i = j + 1
            else:
                end = s.find("]", i + 1)
                if end == -1:
                    return None
                inner = s[i + 1 : end].strip()
                if not inner.isdigit():
                    return None
                tokens.append(("index", int(inner)))
                i = end + 1
            continue
        if ch == "]":
            return None
        start = i
        while i < n and s[i] not in ".[]":
            i += 1
        if i < n and s[i] == "]":
            return None
        seg = s[start:i]
        if not seg:
            return None
        tokens.append(("dot", seg))

    return tokens


def extract_json_path(payload: Any, json_path: str) -> tuple[bool, Any]:
    """Extract a value from decoded JSON via dot notation, bracket indices, or numeric segments."""
    tokens = _tokenize_json_path(json_path)
    if tokens is None:
        return (False, None)

    cur = payload
    for kind, val in tokens:
        if kind == "index":
            if isinstance(cur, list) and 0 <= val < len(cur):
                cur = cur[val]
            else:
                return (False, None)
        elif kind == "key":
            if isinstance(cur, dict) and val in cur:
                cur = cur[val]
            else:
                return (False, None)
        else:
            if isinstance(cur, dict) and val in cur:
                cur = cur[val]
            elif isinstance(cur, list) and val.isdigit():
                idx = int(val)
                if 0 <= idx < len(cur):
                    cur = cur[idx]
                else:
                    return (False, None)
            else:
                return (False, None)
    return (True, cur)


def _try_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        dec = Decimal(str(value).strip())
        return dec if dec.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _json_values_equal(actual: Any, expected: str | None) -> bool:
    if actual is None:
        if expected is None:
            return True
        return str(expected).strip().lower() == "null"

    exp_stripped = "" if expected is None else str(expected).strip()

    if isinstance(actual, bool):
        return exp_stripped.lower() == ("true" if actual else "false")

    if str(actual).strip() == exp_stripped:
        return True

    dec_actual = _try_decimal(actual)
    dec_expected = _try_decimal(exp_stripped)
    if dec_actual is not None and dec_expected is not None:
        return dec_actual == dec_expected

    return False


def _format_json_value(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        rendered = json.dumps(value, ensure_ascii=False)
    else:
        rendered = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    if len(rendered) > 120:
        return rendered[:117] + "..."
    return rendered


def _path_matches(log_path: str, pattern: str) -> bool:
    pat = pattern.strip().lower()
    if not pat:
        return False
    full_lower = (log_path or "").lower()
    path_only_lower = full_lower.split("?", 1)[0]
    if "*" in pat or "?" in pat:
        return fnmatch.fnmatchcase(path_only_lower, pat) or fnmatch.fnmatchcase(full_lower, pat)
    return pat in full_lower


def _build_expected_summary(spec: ApiCheckSpec) -> str:
    json_path = (spec.json_path or "").strip()
    parts: list[str] = []
    if spec.expected_status is not None:
        parts.append(f"status {spec.expected_status}")
    elif not json_path:
        parts.append("status 2xx/3xx")

    if json_path:
        if spec.operator in ("exists", "not_exists", "not_null"):
            parts.append(f"{json_path} {spec.operator}")
        else:
            exp_val = "" if spec.expected_value is None else spec.expected_value
            parts.append(f'{json_path} {spec.operator} "{exp_val}"')

    detail = " & ".join(parts) if parts else "status 2xx/3xx"
    return f"{spec.method} {spec.path_pattern} -> {detail}"


def _evaluate_single_log(
    spec: ApiCheckSpec,
    log: ApiLogEntry,
) -> tuple[bool, str, str | None]:
    json_path = (spec.json_path or "").strip()

    if spec.expected_status is not None:
        status_ok = log.status == spec.expected_status
    elif not json_path:
        status_ok = 200 <= log.status < 400
    else:
        status_ok = True

    base = f"{log.method} {log.path} -> status {log.status}"

    if not json_path:
        return (status_ok, base, None)

    raw_body = (log.response_excerpt or "").strip()
    if not raw_body:
        return (False, f"{base}; Response body is not valid JSON", "Response body is not valid JSON")

    try:
        parsed = json.loads(raw_body)
    except (json.JSONDecodeError, ValueError):
        return (False, f"{base}; Response body is not valid JSON", "Response body is not valid JSON")

    found, val = extract_json_path(parsed, json_path)
    if spec.operator == "not_exists":
        return (status_ok and not found, f"{base}, {json_path} {'present' if found else 'absent'}", None)
    if not found:
        return (False, f"{base}; JSON path '{json_path}' not found", None)

    if spec.operator == "exists":
        json_ok = True
    elif spec.operator == "not_null":
        json_ok = val is not None and str(val).strip() != ""
    elif spec.operator == "equals":
        json_ok = _json_values_equal(val, spec.expected_value)
    else:  # contains
        needle = str(spec.expected_value or "").lower()
        json_ok = val is not None and needle in str(val).lower()

    val_repr = _format_json_value(val)
    actual_summary = f"{base}, {json_path}={val_repr}"
    if spec.operator == "not_null" and not json_ok:
        actual_summary += " (null/empty)"

    return (status_ok and json_ok, actual_summary, None)


def evaluate_api_checks(
    checks: Sequence[ApiCheckSpec | dict[str, Any]],
    logs: Sequence[ApiLogEntry | dict[str, Any]],
) -> list[ApiCheckResult]:
    """Deterministically evaluate API assertions against captured browser API logs."""
    normalized_logs = [
        item if isinstance(item, ApiLogEntry) else ApiLogEntry.model_validate(item)
        for item in logs
    ]
    results: list[ApiCheckResult] = []

    for idx, raw_check in enumerate(checks, start=1):
        spec = (
            raw_check
            if isinstance(raw_check, ApiCheckSpec)
            else ApiCheckSpec.model_validate(raw_check)
        )
        check_id = spec.id or f"apic_{idx}"
        expected_summary = _build_expected_summary(spec)

        matched_logs = [
            log
            for log in normalized_logs
            if (spec.method == "ANY" or log.method.upper() == spec.method)
            and _path_matches(log.path, spec.path_pattern)
        ]

        if not matched_logs:
            results.append(
                ApiCheckResult(
                    check_id=check_id,
                    label=spec.label,
                    passed=False,
                    expected_summary=expected_summary,
                    actual_summary="No matching API request observed during execution.",
                )
            )
            continue

        latest_failure: ApiCheckResult | None = None
        winning_result: ApiCheckResult | None = None

        for log in reversed(matched_logs):
            passed, actual_summary, err = _evaluate_single_log(spec, log)
            candidate = ApiCheckResult(
                check_id=check_id,
                label=spec.label,
                passed=passed,
                matched_method=log.method,
                matched_path=log.path,
                matched_status=log.status,
                matched_step=log.step_number,
                expected_summary=expected_summary,
                actual_summary=actual_summary,
                error=err,
            )
            if passed:
                winning_result = candidate
                break
            if latest_failure is None:
                latest_failure = candidate

        results.append(winning_result if winning_result is not None else latest_failure)  # type: ignore[arg-type]

    return results
