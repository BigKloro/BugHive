"""Run-scoped and SQLite-persistable Site Playbook for cross-case UI adaptation memory.

Stores sanitized, secret-free UI adaptation notes per origin (e.g., renamed labels,
working navigation routes, disabled-vs-error UX patterns) so subsequent test cases
do not repeat the same discovery steps or get tripped by known UI drift.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.browser.guardrails import _contains_credit_card_pattern, mask_sensitive_text
from app.browser.schemas import BrowserRunResult

_WS_RE = re.compile(r"\s+")
_KEY_CLEAN_RE = re.compile(r"[^a-z0-9]+")
_TRANSIENT_NOISE_RE = re.compile(
    r"(?:timed?\s*out|selector_error|not\s+found\s+in\s+current\s+snapshot|err_|http\s*5\d\d|playwright\s+error)",
    re.IGNORECASE,
)


def normalize_note_key(note: str) -> str:
    """Return a canonical deduplication key for a site memory note."""
    cleaned = _KEY_CLEAN_RE.sub(" ", (note or "").lower()).strip()
    return _WS_RE.sub("_", cleaned)[:120]


def sanitize_site_note(raw: str, secrets: Iterable[str] = ()) -> str:
    """Sanitize a site memory note: strip newlines, mask secrets, reject card numbers or noise."""
    text = _WS_RE.sub(" ", (raw or "").strip())
    if not text:
        return ""
    masked = mask_sensitive_text(text, secrets=secrets, is_password_field=False)
    if len(masked) < 8 or _contains_credit_card_pattern(masked):
        return ""
    return masked[:200]


class SitePlaybook:
    """Thread-safe / asyncio-safe in-memory playbook for a single target origin."""

    def __init__(
        self,
        origin: str,
        initial_notes: Iterable[str] = (),
        *,
        max_notes: int = 12,
    ) -> None:
        self.origin = origin
        self.max_notes = max(1, int(max_notes))
        self._notes_by_key: dict[str, str] = {}
        self.record_notes(initial_notes)

    def snapshot_notes(self, limit: int = 8) -> list[str]:
        """Return up to `limit` most recent advisory notes for this origin."""
        values = list(self._notes_by_key.values())
        return values[-max(1, limit) :]

    def record_notes(
        self,
        notes: Iterable[str],
        secrets: Iterable[str] = (),
    ) -> list[str]:
        """Insert sanitized notes, evicting oldest entries past `max_notes`.

        Returns only the newly added (or updated) sanitized note strings.
        """
        added: list[str] = []
        for raw in notes:
            clean = sanitize_site_note(raw, secrets=secrets)
            if not clean:
                continue
            key = normalize_note_key(clean)
            if not key:
                continue
            if self._notes_by_key.get(key) == clean:
                continue
            if key in self._notes_by_key:
                # Refresh recency order
                del self._notes_by_key[key]
            self._notes_by_key[key] = clean
            added.append(clean)

        while len(self._notes_by_key) > self.max_notes:
            oldest_key = next(iter(self._notes_by_key))
            del self._notes_by_key[oldest_key]
        return added

    def extract_reusable_notes(
        self,
        result: BrowserRunResult,
        secrets: Iterable[str] = (),
    ) -> list[str]:
        """Extract concise, reusable UI/navigation notes from a completed BrowserRunResult."""
        candidates: list[str] = []
        for raw in [*result.learned_site_notes, *result.deviation_notes]:
            clean = sanitize_site_note(raw, secrets=secrets)
            if not clean or _TRANSIENT_NOISE_RE.search(clean):
                continue
            candidates.append(clean)
        return candidates
