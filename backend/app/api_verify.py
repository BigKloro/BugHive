"""API-only execution: send each ApiCheckSpec as a real HTTP request and assert on the response.

Deterministic, no LLM. Same per-run host allowlist as the browser agent, read-only guard,
runtime-only placeholder substitution ({{api_token}}, {{username}}, {{password}}) and redaction.
"""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urljoin

import httpx

from app.browser.api_logs import (
    ApiCheckResult,
    ApiCheckSpec,
    ApiLogEntry,
    _build_expected_summary,
    _evaluate_single_log,
    redact_payload_excerpt,
    redact_url_path_and_query,
)
from app.browser.guardrails import (
    is_readonly_request_allowed,
    mask_sensitive_text,
    validate_allowed_url,
)

API_TIMEOUT_S = 15.0


def _sub(value: Any, placeholders: dict[str, str]) -> Any:
    """Replace {{name}} placeholders in strings, recursively through dicts/lists."""
    if isinstance(value, str):
        for key, real in placeholders.items():
            value = value.replace("{{" + key + "}}", real)
        return value
    if isinstance(value, dict):
        return {k: _sub(v, placeholders) for k, v in value.items()}
    if isinstance(value, list):
        return [_sub(v, placeholders) for v in value]
    return value


def _fail(spec: ApiCheckSpec, check_id: str, kind: str, msg: str) -> tuple[str, ApiCheckResult]:
    return kind, ApiCheckResult(
        check_id=check_id,
        label=spec.label,
        passed=False,
        expected_summary=_build_expected_summary(spec),
        actual_summary=msg,
        error=msg,
    )


async def run_api_checks(
    checks: list[ApiCheckSpec],
    *,
    base_url: str,
    allowed_hosts: tuple[str, ...],
    readonly: bool = False,
    verify_tls: bool = True,
    mask_username: bool = False,
    placeholders: dict[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[list[ApiLogEntry], list[ApiCheckResult], str | None]:
    """Return (redacted logs, results, blocker kind). Blocker kind: 'host_blocked' | 'api_request_error' | None."""
    ph = {k: v for k, v in (placeholders or {}).items() if v}
    # The username is substituted but masked only on request: it is an identity, and evidence often needs to show it.
    secrets = tuple(v for k, v in ph.items() if mask_username or k != "username")
    logs: list[ApiLogEntry] = []
    results: list[ApiCheckResult] = []
    blocker: str | None = None

    async with httpx.AsyncClient(
        verify=verify_tls, follow_redirects=False, timeout=API_TIMEOUT_S, transport=transport
    ) as client:
        for idx, spec in enumerate(checks, start=1):
            check_id = spec.id or f"apic_{idx}"
            method = spec.method.upper()
            url = urljoin(base_url, spec.path_pattern.strip())
            if not validate_allowed_url(url, allowed_hosts):
                kind, res = _fail(spec, check_id, "host_blocked", f"Host not in run allowlist: {redact_url_path_and_query(url)}")
                blocker = blocker or kind
                results.append(res)
                continue
            body = _sub(spec.json_body, ph)
            if readonly and not is_readonly_request_allowed(
                method, url, json.dumps(body) if body is not None else None
            ):
                kind, res = _fail(spec, check_id, "api_request_error", f"{method} blocked by read-only mode.")
                blocker = blocker or kind
                results.append(res)
                continue

            t0 = time.perf_counter()
            try:
                resp = await client.request(
                    method,
                    url,
                    headers=_sub(dict(spec.headers), ph),
                    params=_sub(dict(spec.query_params), ph),
                    json=body if body is not None else None,
                )
            except httpx.HTTPError as exc:
                msg = mask_sensitive_text(f"{type(exc).__name__}: {exc}", secrets)
                kind, res = _fail(spec, check_id, "api_request_error", f"Request failed: {msg}")
                blocker = blocker or kind
                results.append(res)
                continue
            duration = round((time.perf_counter() - t0) * 1000.0, 2)
            ctype = resp.headers.get("content-type", "")
            shown_path = redact_url_path_and_query(str(resp.request.url), secrets=secrets)
            # Evaluate on the full raw body; store only the redacted, truncated excerpt.
            raw_log = ApiLogEntry(step_number=idx, method=method, path=shown_path, status=resp.status_code,
                                  ok=resp.is_success, response_excerpt=resp.text)
            passed, actual, err = _evaluate_single_log(spec, raw_log)
            logs.append(raw_log.model_copy(update={
                "duration_ms": duration,
                "content_type": ctype,
                "request_excerpt": redact_payload_excerpt(
                    json.dumps(body) if body is not None else None, content_type="application/json", secrets=secrets
                ),
                "response_excerpt": redact_payload_excerpt(resp.text, content_type=ctype, secrets=secrets),
            }))
            results.append(ApiCheckResult(
                check_id=check_id,
                label=spec.label,
                passed=passed,
                matched_method=method,
                matched_path=shown_path,
                matched_status=resp.status_code,
                matched_step=idx,
                expected_summary=_build_expected_summary(spec),
                actual_summary=mask_sensitive_text(actual, secrets),
                error=err,
            ))
    return logs, results, blocker
