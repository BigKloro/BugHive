"""Safety guardrails enforced on every Playwright Browser Agent run.

- Step budget: default 15, per-run override up to a hard ceiling of 40
- Dynamic per-run host allowlist derived from target URL origin (+ explicit user extras)
- Real payment & Luhn-validated credit-card interaction blocking
- Prompt-injection isolation via <untrusted_page_data> delimiters
- Runtime password masking ([REDACTED])
- State-action loop detection (ok -> warn -> abort on 3rd identical repetition)
"""

from __future__ import annotations

import contextlib
import json
import re
from collections import Counter
from collections.abc import Iterable
from typing import Any, Literal
from urllib.parse import urlparse

from app.browser.schemas import ActionType, InteractiveElement

DEFAULT_MAX_STEPS = 15
MAX_STEP_CAP = 40  # hard ceiling for long multi-screen forms (user-approved 2026-12-15)
REDACTED_PASSWORD_TOKEN = "[REDACTED]"

_DELIMITER_TAG_RE = re.compile(r"</?\s*untrusted_page_data\s*>", re.IGNORECASE)
_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[\s-]?){13,19}(?!\d)")
_PAYMENT_FIELD_RE = re.compile(
    r"(credit[\s_-]?card|card[\s_-]?num|cardnumber|cc[\s_-]?(num|number|exp|csc|cvv|cvc)|"
    r"\bcvv\b|\bcvc\b|security[\s_-]?code|expir(y|ation)[\s_-]?date|\biban\b|"
    r"routing[\s_-]?num|bank[\s_-]?account|stripe[\s_-]?card|paypal)",
    re.IGNORECASE,
)
_PAYMENT_SUBMIT_RE = re.compile(
    r"(pay\s+now|charge\s+card|authorize\s+payment|submit\s+payment|complete\s+payment)",
    re.IGNORECASE,
)


def clamp_max_steps(requested_max_steps: int, cap: int = MAX_STEP_CAP) -> int:
    """Clamp requested step budget to [1, MAX_STEP_CAP] (hard ceiling 40)."""
    return max(1, min(int(requested_max_steps), cap))


_WEB_PORTS = frozenset({80, 443})


def _parse_host_entry(raw: str) -> tuple[str, int | None] | None:
    """Parse an allowlist entry (`host`, `host:port`, `[v6]:port` or a URL) into (host, port).

    Port None means the default web ports 80 and 443, so an http -> https upgrade stays allowed.
    """
    cleaned = (raw or "").strip().lower()
    if not cleaned:
        return None
    parsed = urlparse(cleaned if "://" in cleaned else "//" + cleaned)
    try:
        port = parsed.port
    except ValueError:
        return None
    if not parsed.hostname:
        return None
    return parsed.hostname, (None if port in _WEB_PORTS else port)


def _format_host_entry(host: str, port: int | None) -> str:
    shown = f"[{host}]" if ":" in host else host
    return shown if port is None else f"{shown}:{port}"


def allowed_hosts_for_url(
    target_url: str,
    extra_allowed_hosts: Iterable[str] = (),
) -> tuple[str, ...]:
    """Derive a per-run host allowlist locked to the target URL origin plus explicit extras.

    Entries are `host` (ports 80/443) or `host:port` when the target or extra names another port.
    """
    hosts: list[str] = []
    parsed = urlparse((target_url or "").strip())
    if parsed.scheme.lower() in {"http", "https"} and parsed.hostname:
        target = _parse_host_entry(parsed.netloc.rsplit("@", 1)[-1])
        if target:
            hosts.append(_format_host_entry(*target))
    for raw in extra_allowed_hosts:
        entry = _parse_host_entry(raw)
        if entry and _format_host_entry(*entry) not in hosts:
            hosts.append(_format_host_entry(*entry))
    return tuple(hosts)


def host_resolver_rules(allowed_hosts: Iterable[str]) -> str:
    """Build Chromium `--host-resolver-rules` that make every host outside the allowlist unresolvable.

    Playwright routing never sees redirect hops; this blocks them (and WebSockets) in the network stack.
    ponytail: a system proxy resolves names itself, so behind one only routing and the per-step URL
    check apply. Resolver rules know hosts, not ports: a redirect hop to another port on an allowed
    host is caught afterwards (_on_request), not prevented.
    """
    rules = ["MAP * ~NOTFOUND"]
    for entry in allowed_hosts:
        parsed = _parse_host_entry(entry)
        if not parsed:
            continue
        host = parsed[0]
        with contextlib.suppress(UnicodeError):
            ascii_host = host if ":" in host else host.encode("idna").decode("ascii")
            # No `*` or `,`: a crafted host entry must not widen the rules.
            if re.fullmatch(r"[a-z0-9._-]+|[0-9a-f:.]+", ascii_host) and f"EXCLUDE {ascii_host}" not in rules:
                rules.append(f"EXCLUDE {ascii_host}")
    return ", ".join(rules)


def validate_allowed_url(
    url: str,
    allowed_hosts: Iterable[str],
) -> bool:
    """Return True iff `url` is http(s) with no embedded credentials and its host and port are allowed.

    A `host` entry allows ports 80 and 443; a `host:port` entry allows only that port.
    """
    if not url or not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned:
        return False

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        return False
    if parsed.username or parsed.password:
        return False
    if not parsed.hostname:
        return False
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError:
        return False

    entries = {e for e in (_parse_host_entry(h) for h in allowed_hosts if h) if e}
    host = parsed.hostname.lower()
    return (host, port) in entries or (port in _WEB_PORTS and (host, None) in entries)


def origin_for_url(url: str) -> str:
    """Return normalized `scheme://netloc` origin for an http(s) URL, or empty string."""
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or parsed.username or parsed.password or not parsed.netloc:
        return ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _passes_luhn(digits: str) -> bool:
    """Return True if an all-digit string satisfies the Luhn checksum."""
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    total = 0
    for idx, ch in enumerate(digits[::-1]):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _contains_credit_card_pattern(text: str) -> bool:
    """Return True if text contains a Luhn-valid 13-19 digit payment card number."""
    for match in _CARD_CANDIDATE_RE.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if _passes_luhn(digits):
            return True
    return False


def _element_descriptor_text(target: InteractiveElement | None) -> str:
    if target is None:
        return ""
    parts = [
        target.dom_id or "",
        target.data_test or "",
        target.name or "",
        target.placeholder or "",
        target.aria_label or "",
        target.text or "",
    ]
    return " ".join(p for p in parts if p)


def check_payment_safety(
    action: ActionType,
    text_value: str | None,
    target: InteractiveElement | None,
) -> bool:
    """Return True when the proposed action is safe; False if it touches real payment flows."""
    if text_value and _contains_credit_card_pattern(text_value):
        return False

    descriptor = _element_descriptor_text(target)
    if action == "fill" and descriptor and _PAYMENT_FIELD_RE.search(descriptor):
        return False

    return not (action == "click" and bool(descriptor) and bool(_PAYMENT_SUBMIT_RE.search(descriptor)))


def check_fill_form_safety(
    fields: Iterable[Any],
    elements_by_id: dict[int, InteractiveElement],
) -> bool:
    """Validate every field in a batched `fill_form` action against payment safety rules."""
    for item in fields:
        el_id = getattr(item, "element_id", None)
        val = getattr(item, "text_value", None)
        target = elements_by_id.get(el_id) if el_id is not None else None
        if not check_payment_safety("fill", val, target):
            return False
    return True


def wrap_untrusted_page_data(raw_text: str) -> str:
    """Neutralize embedded delimiter tags and wrap DOM text in <untrusted_page_data>."""
    sanitized = _DELIMITER_TAG_RE.sub("[REDACTED_TAG]", raw_text or "")
    return f"<untrusted_page_data>\n{sanitized.strip()}\n</untrusted_page_data>"


def mask_sensitive_text(
    text: str | None,
    secrets: Iterable[str] = (),
    is_password_field: bool = False,
) -> str:
    """Mask password values and any known runtime secrets before logging or saving traces."""
    if is_password_field:
        return REDACTED_PASSWORD_TOKEN
    if not text:
        return ""
    masked = text
    for secret in secrets:
        if secret and secret in masked:
            masked = masked.replace(secret, REDACTED_PASSWORD_TOKEN)
    return masked


class LoopDetector:
    """Detects repeated identical (url_path, dom_hash, action, element_id, masked_value) steps."""

    def __init__(self) -> None:
        self._counts: Counter[tuple[str, str, ActionType, int | None, str]] = Counter()

    def record(
        self,
        url_path: str,
        dom_hash: str,
        action: ActionType,
        element_id: int | None = None,
        masked_value: str | None = None,
    ) -> Literal["ok", "warn", "abort"]:
        signature = (url_path, dom_hash, action, element_id, masked_value or "")
        self._counts[signature] += 1
        count = self._counts[signature]
        if count == 1:
            return "ok"
        if count == 2:
            return "warn"
        return "abort"

    def reset(self) -> None:
        self._counts.clear()


# Cross-TC context (sequential flows): only short, non-secret identifiers may be carried forward.
_CAPTURE_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_SECRETISH_KEY_PARTS = frozenset(
    {"password", "passwd", "pwd", "pass", "token", "secret", "key", "apikey", "cookie", "session",
     "auth", "otp", "pin", "cvv", "cvc", "card", "credential", "credentials"}
)
MAX_CAPTURED_VARS = 10


def is_safe_capture_key(key: str) -> bool:
    return bool(_CAPTURE_KEY_RE.match(key)) and not (set(key.split("_")) & _SECRETISH_KEY_PARTS)


def sanitize_captured_vars(raw: dict[str, Any] | None, secrets: Iterable[str] = ()) -> dict[str, str]:
    """Keep up to 10 `snake_case -> short value` pairs; drop secret-looking keys and any value holding a secret."""
    live = [s for s in secrets if s]
    out: dict[str, str] = {}
    for k, v in (raw or {}).items():
        key, val = str(k).strip().lower(), str(v).strip()
        if not is_safe_capture_key(key) or not val or len(val) > 200 or any(s in val for s in live):
            continue
        out[key] = val
        if len(out) >= MAX_CAPTURED_VARS:
            break
    return out


# Read-only mode: block every write except logging in/out and GraphQL queries.
# QUERY = safe, idempotent read method with a body (IETF httpbis draft); real SPAs use it for search.
_READONLY_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "QUERY"})
# The LAST path segment must be an auth verb (`/api/auth/login`, `/oauth/token`), so
# `/auth/users/12/delete` no longer slips through because some segment says "auth".
_READONLY_AUTH_LAST_SEGMENTS = frozenset(
    {"login", "signin", "sign-in", "logout", "signout", "sign-out", "authenticate", "token",
     "refresh", "session", "sessions"}
)
# ...unless the path is about money or orders (`/api/payment/token` tokenizes a card).
_READONLY_WRITE_SEGMENTS = frozenset(
    {"payment", "payments", "pay", "card", "cards", "checkout", "order", "orders", "transfer",
     "transfers", "transaction", "transactions"}
)
_GRAPHQL_LAST_SEGMENTS = frozenset({"graphql", "gql"})
_GQL_STRINGS_RE = re.compile(r'"""(?:.|\n)*?"""|"(?:\\.|[^"\\])*"|#[^\n]*')
_GQL_WRITE_OP_RE = re.compile(r"(?:^|[\s}])(?:mutation|subscription)\b", re.IGNORECASE)


def _graphql_is_query_only(body: str | None) -> bool:
    """True iff every operation in a GraphQL POST body is a query (persisted/unknown -> False)."""
    try:
        payload = json.loads(body or "")
    except ValueError:
        return False
    ops = payload if isinstance(payload, list) else [payload]
    if not ops:
        return False
    for op in ops:
        query = op.get("query") if isinstance(op, dict) else None
        if not isinstance(query, str) or not query.strip():
            return False  # persisted query hash: cannot prove it is a read
        if _GQL_WRITE_OP_RE.search(_GQL_STRINGS_RE.sub(" ", query)):
            return False
    return True


def is_readonly_request_allowed(method: str, url: str, body: str | None = None) -> bool:
    """Return True if an HTTP request is permitted under Read-Only Mode."""
    if (method or "GET").upper() in _READONLY_SAFE_METHODS:
        return True
    segments = [seg.lower() for seg in (urlparse(url or "").path or "").split("/") if seg]
    if not segments:
        return False
    if segments[0] == "cdn-cgi":  # Cloudflare's own endpoints (bot challenge, beacons), never app writes
        return True
    if segments[-1] in _GRAPHQL_LAST_SEGMENTS:
        return _graphql_is_query_only(body)
    return segments[-1] in _READONLY_AUTH_LAST_SEGMENTS and not (set(segments) & _READONLY_WRITE_SEGMENTS)
