"""Read-only Database Verification package for BugHive (SQLite + PostgreSQL)."""

from __future__ import annotations

from app.db_verify.guardrails import (
    DB_STATEMENT_TIMEOUT_MS,
    MAX_DB_ROWS,
    MAX_SAMPLE_ROWS,
    REDACTED_DB_VALUE,
    DbGuardrailError,
    detect_db_engine,
    extract_named_params,
    is_sensitive_column,
    mask_dsn,
    mask_row_values,
    translate_named_params_to_pg,
    validate_readonly_sql,
)
from app.db_verify.runner import (
    DbConnectionError,
    evaluate_db_assertion,
    resolve_check_params,
    run_db_checks,
    test_db_connection,
)
from app.db_verify.schemas import (
    DbAssertionType,
    DbCheckResult,
    DbCheckSpec,
    DbCompareOperator,
    DbConnectionTestResult,
    DbEngine,
    DbProfilePublic,
    ExecutionMode,
)

__all__ = [
    "DB_STATEMENT_TIMEOUT_MS",
    "MAX_DB_ROWS",
    "MAX_SAMPLE_ROWS",
    "REDACTED_DB_VALUE",
    "DbAssertionType",
    "DbCheckResult",
    "DbCheckSpec",
    "DbCompareOperator",
    "DbConnectionError",
    "DbConnectionTestResult",
    "DbEngine",
    "DbGuardrailError",
    "DbProfilePublic",
    "ExecutionMode",
    "detect_db_engine",
    "evaluate_db_assertion",
    "extract_named_params",
    "is_sensitive_column",
    "mask_dsn",
    "mask_row_values",
    "resolve_check_params",
    "run_db_checks",
    "test_db_connection",
    "translate_named_params_to_pg",
    "validate_readonly_sql",
]
