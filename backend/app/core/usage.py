"""Token usage metering for local CLI calls, attributed via contextvars (no plumbing through callers).

`with metering(meter_a, meter_b): ...` makes every `claude -p` call inside that context (including
asyncio tasks created there) add its usage to each open meter. Only aggregates are kept, so a
1,000-case run stores one small dict per case and one per phase.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from pydantic import BaseModel

PHASES = ("generate", "execute", "signoff", "flow_analysis")


class TokenUsage(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens + self.output_tokens

    def add_cli_output(self, out: dict[str, Any]) -> None:
        u = out.get("usage") or {}
        self.calls += 1
        self.input_tokens += int(u.get("input_tokens") or 0)
        self.cache_read_tokens += int(u.get("cache_read_input_tokens") or 0)
        self.cache_write_tokens += int(u.get("cache_creation_input_tokens") or 0)
        self.output_tokens += int(u.get("output_tokens") or 0)
        self.cost_usd = round(self.cost_usd + float(out.get("total_cost_usd") or 0.0), 6)

    def merged(self, other: TokenUsage | dict[str, Any] | None) -> TokenUsage:
        o = other if isinstance(other, TokenUsage) else TokenUsage.model_validate(other or {})
        return TokenUsage(
            calls=self.calls + o.calls,
            input_tokens=self.input_tokens + o.input_tokens,
            cache_read_tokens=self.cache_read_tokens + o.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + o.cache_write_tokens,
            output_tokens=self.output_tokens + o.output_tokens,
            cost_usd=round(self.cost_usd + o.cost_usd, 6),
        )


_open_meters: ContextVar[tuple[TokenUsage, ...]] = ContextVar("bughive_open_meters", default=())


@contextmanager
def metering(*meters: TokenUsage) -> Iterator[None]:
    prev = _open_meters.get()
    _open_meters.set(prev + meters)
    try:
        yield
    finally:
        _open_meters.set(prev)  # not reset(token): an SSE generator may be closed from another context


def record_cli_output(out: dict[str, Any]) -> None:
    for meter in _open_meters.get():
        meter.add_cli_output(out)


def add_phase_usage(existing: dict[str, Any] | None, phase: str, usage: TokenUsage) -> dict[str, Any]:
    """Accumulate `usage` into a run's per-phase dict (reruns add up: it is money spent on the run)."""
    totals = dict(existing or {})
    if usage.calls:
        totals[phase] = TokenUsage.model_validate(totals.get(phase) or {}).merged(usage).model_dump()
    return totals
