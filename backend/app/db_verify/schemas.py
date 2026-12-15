"""Pydantic schemas for BugHive read-only Database Verification."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ExecutionMode = Literal["ui", "ui_db", "db_only", "api_only"]
DbEngine = Literal["sqlite", "postgresql", "mssql", "mysql"]
DbAssertionType = Literal["row_count", "field_equals", "field_contains", "not_null", "no_rows"]
DbCompareOperator = Literal["==", "!=", ">=", "<=", ">", "<"]


class DbCheckSpec(BaseModel):
    """Read-only SQL verification check attached to a test case."""

    id: str = ""
    label: str = Field(..., min_length=1, max_length=200)
    query: str = Field(..., min_length=6, max_length=4000)
    params_template: dict[str, str] = Field(default_factory=dict)
    assertion_type: DbAssertionType = "row_count"
    column: str | None = None
    operator: DbCompareOperator = ">="
    expected: str | None = None


class DbCheckResult(BaseModel):
    """Deterministic result of executing a single read-only DB check."""

    check_id: str
    label: str
    query: str
    passed: bool
    engine: DbEngine | None = None
    row_count: int = 0
    columns: list[str] = Field(default_factory=list)
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)
    expected_summary: str = ""
    actual_summary: str = ""
    error: str | None = None
    duration_ms: float = 0.0


class DbProfilePublic(BaseModel):
    """Public metadata for a configured read-only DB profile (never exposes credentials)."""

    name: str
    engine: DbEngine
    masked_target: str


class DbConnectionTestResult(BaseModel):
    """Outcome of a read-only database connectivity check (`SELECT 1`)."""

    ok: bool
    engine: DbEngine | None = None
    masked_target: str = ""
    latency_ms: float = 0.0
    detail: str = ""
