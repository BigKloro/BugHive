"""Read-only database verification runner for SQLite and PostgreSQL targets."""

from __future__ import annotations

import os
import re
import sqlite3
import time
from collections.abc import Iterable, Sequence
from contextlib import suppress
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote, urlparse

from app.db_verify.guardrails import (
    _SQLITE_FILE_SUFFIXES,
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
from app.db_verify.schemas import (
    DbCheckResult,
    DbCheckSpec,
    DbConnectionTestResult,
    DbEngine,
)

_SAFE_CONTEXT_KEYS: frozenset[str] = frozenset(
    {"login_username", "persona", "test_id", "run_id"}
)
_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_PG_PLACEHOLDER_OR_PCT_RE = re.compile(r"(%\([A-Za-z_][A-Za-z0-9_]*\)s|%%|%)")
_MAX_ERROR_LEN = 400


class DbConnectionError(Exception):
    """Raised when a read-only database connection cannot be established."""

    def __init__(self, message: str, *, masked_target: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.masked_target = masked_target


def resolve_check_params(
    params_template: dict[str, str],
    context: dict[str, str],
    *,
    query: str = "",
) -> dict[str, Any]:
    """Resolve `{{key}}` tokens and auto-bind `:key` params using safe context keys only."""
    from app.browser.guardrails import (
        is_safe_capture_key,  # lazy: avoids config <-> browser import cycle
    )

    safe_ctx: dict[str, str] = {
        k: str(v)
        for k, v in (context or {}).items()
        if (k in _SAFE_CONTEXT_KEYS or is_safe_capture_key(k)) and v is not None
    }

    def _replace_token(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in safe_ctx:
            return safe_ctx[key]
        return match.group(0)

    resolved: dict[str, Any] = {}
    for param_name, raw_value in (params_template or {}).items():
        if isinstance(raw_value, str):
            resolved[param_name] = _TEMPLATE_VAR_RE.sub(_replace_token, raw_value)
        else:
            resolved[param_name] = raw_value

    if query:
        for param_name in extract_named_params(query):
            if param_name not in resolved and param_name in safe_ctx:
                resolved[param_name] = safe_ctx[param_name]

    return resolved


def _lookup_column(row: dict[str, Any], column: str) -> tuple[bool, Any]:
    if column in row:
        return True, row[column]
    target = column.strip().lower()
    for key, val in row.items():
        if key.lower() == target:
            return True, val
    return False, None


def _try_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        dec = Decimal(str(value).strip())
        return dec if dec.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _format_actual_cell(column: str, value: Any) -> str:
    if is_sensitive_column(column):
        return REDACTED_DB_VALUE
    if value is None:
        return "NULL"
    text = str(value)
    if len(text) > 120:
        text = text[:117] + "..."
    return text


def _compare_row_count(
    operator: str,
    count: int,
    target: int,
    *,
    truncated: bool,
) -> bool:
    if not truncated:
        if operator == "==":
            return count == target
        if operator == "!=":
            return count != target
        if operator == ">=":
            return count >= target
        if operator == "<=":
            return count <= target
        if operator == ">":
            return count > target
        if operator == "<":
            return count < target
        return False

    # When truncated is True, the actual row count N strictly exceeds `count` (N >= count + 1).
    min_actual = count + 1
    if operator == ">=":
        return min_actual >= target
    if operator == ">":
        return min_actual > target
    if operator == "!=":
        return target <= count
    # For ==, <=, <: either definitely false (target <= count) or unverifiable above row cap.
    return False


def _values_equal(actual: Any, expected: str | None) -> bool:
    if actual is None:
        return expected is None

    exp_raw = "" if expected is None else str(expected)
    exp_stripped = exp_raw.strip()
    exp_lower = exp_stripped.lower()

    # Handle boolean comparisons (including SQLite 1/0 boolean convention)
    if isinstance(actual, bool):
        if actual is True:
            return exp_lower in {"true", "1"}
        return exp_lower in {"false", "0"}

    if exp_lower in {"true", "false"}:
        actual_lower = str(actual).strip().lower()
        if exp_lower == "true" and actual_lower in {"true", "1"}:
            return True
        if exp_lower == "false" and actual_lower in {"false", "0"}:
            return True

    # Exact trimmed string match
    if str(actual).strip() == exp_stripped:
        return True

    # Numeric Decimal equality (e.g. 29.99 == "29.990")
    dec_actual = _try_decimal(actual)
    dec_expected = _try_decimal(exp_stripped)
    if dec_actual is not None and dec_expected is not None:
        return dec_actual == dec_expected

    return False


def evaluate_db_assertion(
    spec: DbCheckSpec,
    rows: list[dict[str, Any]],
    *,
    truncated: bool = False,
) -> tuple[bool, str, str]:
    """Deterministically evaluate a DB check assertion against fetched rows."""
    count = len(rows)
    row_count_text = (
        f"{count}+ rows (capped at {MAX_DB_ROWS})" if truncated else f"{count} row(s)"
    )

    if spec.assertion_type == "no_rows":
        return (count == 0, "0 rows", row_count_text)

    if spec.assertion_type == "row_count":
        raw_expected = (spec.expected if spec.expected is not None else "1").strip() or "1"
        expected_summary = f"row_count {spec.operator} {raw_expected}"
        try:
            target = int(raw_expected)
        except ValueError:
            return (
                False,
                expected_summary,
                f"Invalid integer expected row count: '{raw_expected}'",
            )
        passed = _compare_row_count(spec.operator, count, target, truncated=truncated)
        return (passed, expected_summary, row_count_text)

    col = (spec.column or "").strip()

    if spec.assertion_type == "not_null":
        if not col:
            return (False, "column IS NOT NULL", "No column specified for not_null assertion")
        expected_summary = f"{col} IS NOT NULL"
        if count == 0:
            return (False, expected_summary, "0 rows returned")
        found, val = _lookup_column(rows[0], col)
        if not found:
            return (
                False,
                expected_summary,
                f"Column '{col}' not found in {list(rows[0].keys())}",
            )
        passed = val is not None and str(val).strip() != ""
        return (passed, expected_summary, f"{col}={_format_actual_cell(col, val)}")

    if spec.assertion_type == "field_equals":
        exp_text = "" if spec.expected is None else str(spec.expected)
        if not col:
            return (
                False,
                f"column == {exp_text}",
                "No column specified for field_equals assertion",
            )
        expected_summary = f"{col} == {exp_text}"
        if count == 0:
            return (False, expected_summary, "0 rows returned")
        found, val = _lookup_column(rows[0], col)
        if not found:
            return (
                False,
                expected_summary,
                f"Column '{col}' not found in {list(rows[0].keys())}",
            )
        passed = _values_equal(val, spec.expected)
        return (passed, expected_summary, f"{col}={_format_actual_cell(col, val)}")

    if spec.assertion_type == "field_contains":
        needle = "" if spec.expected is None else str(spec.expected)
        if not col:
            return (
                False,
                f"column contains '{needle}'",
                "No column specified for field_contains assertion",
            )
        expected_summary = f"{col} contains '{needle}'"
        if count == 0:
            return (False, expected_summary, "0 rows returned")
        found, val = _lookup_column(rows[0], col)
        if not found:
            return (
                False,
                expected_summary,
                f"Column '{col}' not found in {list(rows[0].keys())}",
            )
        if val is None:
            return (False, expected_summary, f"{col}=NULL")
        passed = needle.lower() in str(val).lower()
        return (passed, expected_summary, f"{col}={_format_actual_cell(col, val)}")

    return (
        False,
        f"assertion {spec.assertion_type}",
        f"Unsupported assertion type: {spec.assertion_type}",
    )


def _extract_dsn_password(dsn: str) -> str:
    base = (dsn or "").strip().split("#", 1)[0].split("?", 1)[0]
    if "://" not in base:
        return ""
    _, rest = base.split("://", 1)
    authority = rest.partition("/")[0]
    if "@" not in authority:
        return ""
    userinfo = authority.rsplit("@", 1)[0]
    if ":" not in userinfo:
        return ""
    return userinfo.split(":", 1)[1]


def _sanitize_db_error(
    exc: Exception,
    dsn: str,
    masked_target: str,
    secrets: Iterable[str] = (),
) -> str:
    msg = str(exc) or exc.__class__.__name__
    if dsn and dsn in msg:
        msg = msg.replace(dsn, masked_target or REDACTED_DB_VALUE)

    dsn_password = _extract_dsn_password(dsn)
    all_secrets = [s for s in secrets if s]
    if dsn_password:
        all_secrets.append(dsn_password)

    for secret in sorted(set(all_secrets), key=len, reverse=True):
        if secret in msg:
            msg = msg.replace(secret, REDACTED_DB_VALUE)

    if len(msg) > _MAX_ERROR_LEN:
        msg = msg[: _MAX_ERROR_LEN - 3] + "..."
    return msg


def _resolve_sqlite_path(dsn: str, project_root: Path | None = None) -> Path:
    cleaned = dsn.strip().split("#", 1)[0].split("?", 1)[0]
    if cleaned.lower().startswith("sqlite:////"):
        raw_path = cleaned[len("sqlite:///") :]
        path = Path(raw_path)
    elif cleaned.lower().startswith("sqlite:///"):
        raw_path = cleaned[len("sqlite:///") :]
        path = Path(raw_path)
        if not path.is_absolute() and project_root is not None:
            path = project_root / path
    elif cleaned.lower().startswith("sqlite://"):
        raw_path = cleaned[len("sqlite://") :]
        path = Path(raw_path)
        if not path.is_absolute() and project_root is not None:
            path = project_root / path
    else:
        path = Path(cleaned)
        if not path.is_absolute() and project_root is not None:
            path = project_root / path
    return path


def _connect_sqlite_readonly(
    dsn: str,
    *,
    masked_target: str,
    project_root: Path | None = None,
) -> sqlite3.Connection:
    db_path = _resolve_sqlite_path(dsn, project_root=project_root)
    # Check before touching the filesystem: even exists() on a UNC path makes Windows
    # connect to that server and send the user's NTLM credentials.
    if os.path.splitdrive(str(db_path))[0].startswith(("\\\\", "//")):
        raise DbConnectionError(
            "SQLite database must be a local file, not a network or device path.",
            masked_target=masked_target,
        )
    # The suffix keeps other local SQLite stores (browser cookies, history) out of reach.
    if db_path.suffix.lower() not in _SQLITE_FILE_SUFFIXES:
        raise DbConnectionError(
            "SQLite database file must end in .sqlite, .sqlite3 or .db.",
            masked_target=masked_target,
        )
    if not db_path.exists() or not db_path.is_file():
        raise DbConnectionError(
            f"SQLite database file not found: {masked_target}",
            masked_target=masked_target,
        )

    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    try:
        conn = sqlite3.connect(
            uri,
            uri=True,
            timeout=DB_STATEMENT_TIMEOUT_MS / 1000.0,
        )
        conn.execute("PRAGMA query_only = ON")
        conn.row_factory = sqlite3.Row
        return conn
    except Exception as exc:
        raise DbConnectionError(
            _sanitize_db_error(exc, dsn, masked_target),
            masked_target=masked_target,
        ) from exc


def _connect_postgres_readonly(
    dsn: str,
    *,
    masked_target: str,
) -> Any:
    try:
        import psycopg
    except ImportError as exc:
        raise DbConnectionError(
            "PostgreSQL driver 'psycopg' is not installed. "
            "Install with `pip install psycopg[binary]`.",
            masked_target=masked_target,
        ) from exc

    options = (
        f"-c default_transaction_read_only=on "
        f"-c statement_timeout={DB_STATEMENT_TIMEOUT_MS}"
    )
    try:
        return psycopg.connect(
            dsn,
            connect_timeout=5,
            options=options,
            autocommit=True,
        )
    except Exception as exc:
        raise DbConnectionError(
            _sanitize_db_error(exc, dsn, masked_target),
            masked_target=masked_target,
        ) from exc


def _dsn_parts(dsn: str) -> dict[str, Any]:
    parsed = urlparse(dsn.strip())
    return {
        "host": parsed.hostname or "",
        "port": parsed.port,
        "user": unquote(parsed.username or ""),
        "password": unquote(parsed.password or ""),
        "database": unquote(parsed.path.lstrip("/")),
    }


def _connect_mysql_readonly(dsn: str, *, masked_target: str) -> Any:
    try:
        import pymysql
    except ImportError as exc:
        raise DbConnectionError(
            "MySQL driver 'pymysql' is not installed. Install with `pip install pymysql`.",
            masked_target=masked_target,
        ) from exc
    p = _dsn_parts(dsn)
    try:
        return pymysql.connect(
            host=p["host"],
            port=p["port"] or 3306,
            user=p["user"],
            password=p["password"],
            database=p["database"] or None,
            connect_timeout=5,
            autocommit=True,
            init_command=(
                "SET SESSION TRANSACTION READ ONLY, "
                f"SESSION max_execution_time={DB_STATEMENT_TIMEOUT_MS}"
            ),
        )
    except Exception as exc:
        raise DbConnectionError(
            _sanitize_db_error(exc, dsn, masked_target), masked_target=masked_target
        ) from exc


def _connect_mssql_readonly(dsn: str, *, masked_target: str) -> Any:
    try:
        import pymssql
    except ImportError as exc:
        raise DbConnectionError(
            "SQL Server driver 'pymssql' is not installed. Install with `pip install pymssql`.",
            masked_target=masked_target,
        ) from exc
    p = _dsn_parts(dsn)
    try:
        # ponytail: pymssql has no ApplicationIntent=ReadOnly; writes are blocked by the SQL
        # guardrail and every query is rolled back (autocommit off). Use pyodbc for AG read replicas.
        return pymssql.connect(
            server=p["host"],
            port=str(p["port"] or 1433),
            user=p["user"],
            password=p["password"],
            database=p["database"] or "",
            login_timeout=5,
            timeout=max(1, DB_STATEMENT_TIMEOUT_MS // 1000),
            autocommit=False,
        )
    except Exception as exc:
        raise DbConnectionError(
            _sanitize_db_error(exc, dsn, masked_target), masked_target=masked_target
        ) from exc


def _open_readonly_connection(
    dsn: str,
    *,
    engine: DbEngine,
    masked_target: str,
    project_root: Path | None = None,
) -> Any:
    if engine == "sqlite":
        return _connect_sqlite_readonly(
            dsn, masked_target=masked_target, project_root=project_root
        )
    if engine == "mysql":
        return _connect_mysql_readonly(dsn, masked_target=masked_target)
    if engine == "mssql":
        return _connect_mssql_readonly(dsn, masked_target=masked_target)
    return _connect_postgres_readonly(dsn, masked_target=masked_target)


def _escape_literal_percent_for_pg(pg_sql: str) -> str:
    """Escape literal `%` as `%%` while preserving `%(name)s` placeholders and existing `%%`."""
    return _PG_PLACEHOLDER_OR_PCT_RE.sub(
        lambda m: "%%" if m.group(1) == "%" else m.group(1),
        pg_sql,
    )


def _execute_query_rows(
    conn: Any,
    *,
    engine: DbEngine,
    cleaned_sql: str,
    params: dict[str, Any],
) -> tuple[list[str], list[dict[str, Any]]]:
    if engine == "sqlite":
        cur = conn.execute(cleaned_sql, params)
        try:
            columns = [desc[0] for desc in (cur.description or ())]
            fetched = cur.fetchmany(MAX_DB_ROWS + 1)
        finally:
            cur.close()
    else:
        pg_sql = translate_named_params_to_pg(cleaned_sql)
        has_named_params = bool(extract_named_params(cleaned_sql))
        with conn.cursor() as cur:
            if has_named_params:
                cur.execute(_escape_literal_percent_for_pg(pg_sql), params)
            else:
                cur.execute(pg_sql)
            columns = [desc[0] for desc in (cur.description or ())]
            fetched = cur.fetchmany(MAX_DB_ROWS + 1)
        if engine == "mssql":
            conn.rollback()  # never keep anything a SELECT might have touched

    rows: list[dict[str, Any]] = []
    for row in fetched:
        if isinstance(row, dict):
            rows.append(dict(row))
        else:
            rows.append(dict(zip(columns, tuple(row), strict=False)))
    if not columns and rows:
        columns = list(rows[0].keys())
    return columns, rows


def test_db_connection(
    dsn: str,
    *,
    project_root: Path | None = None,
) -> DbConnectionTestResult:
    """Verify read-only connectivity to a SQLite or PostgreSQL target via `SELECT 1`."""
    started = time.perf_counter()
    masked = mask_dsn(dsn)
    try:
        engine = detect_db_engine(dsn)
    except DbGuardrailError as exc:
        return DbConnectionTestResult(
            ok=False,
            engine=None,
            masked_target=masked,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            detail=str(exc),
        )

    conn: Any = None
    try:
        conn = _open_readonly_connection(
            dsn, engine=engine, masked_target=masked, project_root=project_root
        )
        if engine == "sqlite":
            cur = conn.execute("SELECT 1")
            try:
                cur.fetchone()
            finally:
                cur.close()
        else:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()

        return DbConnectionTestResult(
            ok=True,
            engine=engine,
            masked_target=masked,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            detail=f"Read-only {engine} connection succeeded ({masked}).",
        )
    except DbConnectionError as exc:
        return DbConnectionTestResult(
            ok=False,
            engine=engine,
            masked_target=masked,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            detail=exc.message,
        )
    except Exception as exc:  # noqa: BLE001 - isolate arbitrary DB driver errors into result
        return DbConnectionTestResult(
            ok=False,
            engine=engine,
            masked_target=masked,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            detail=_sanitize_db_error(exc, dsn, masked),
        )
    finally:
        if conn is not None:
            with suppress(Exception):
                conn.close()


# Prevent pytest from collecting this helper when imported directly into test modules.
test_db_connection.__test__ = False  # type: ignore[attr-defined]


def run_db_checks(
    checks: Sequence[DbCheckSpec],
    *,
    dsn: str,
    context: dict[str, str] | None = None,
    secrets: Iterable[str] = (),
    project_root: Path | None = None,
) -> tuple[list[DbCheckResult], Literal["ok", "connection_error", "query_blocked"]]:
    """Validate and run read-only DB checks against a SQLite or PostgreSQL target."""
    if not checks:
        return [], "ok"

    # 1. Validate EVERY query with SQL guardrails before opening any DB connection.
    cleaned_queries: list[str] = []
    validation_errors: list[str | None] = []
    has_blocked = False
    for spec in checks:
        try:
            cleaned_queries.append(validate_readonly_sql(spec.query))
            validation_errors.append(None)
        except DbGuardrailError as exc:
            has_blocked = True
            cleaned_queries.append(spec.query)
            validation_errors.append(f"Query blocked by read-only guardrail: {exc}")

    if has_blocked:
        blocked_results: list[DbCheckResult] = []
        for idx, spec in enumerate(checks):
            check_id = spec.id or f"db_check_{idx + 1}"
            err = validation_errors[idx] or (
                "Skipped because another DB check in this test was blocked by guardrails."
            )
            blocked_results.append(
                DbCheckResult(
                    check_id=check_id,
                    label=spec.label,
                    query=cleaned_queries[idx],
                    passed=False,
                    error=err,
                )
            )
        return blocked_results, "query_blocked"

    # 2. Detect engine and establish a single read-only DB connection.
    masked = mask_dsn(dsn)
    secret_tuple = tuple(sorted({s for s in secrets if s}, key=len, reverse=True))
    engine: DbEngine | None = None
    try:
        engine = detect_db_engine(dsn)
        conn = _open_readonly_connection(
            dsn, engine=engine, masked_target=masked, project_root=project_root
        )
    except (DbGuardrailError, DbConnectionError) as exc:
        err_msg = exc.message if isinstance(exc, DbConnectionError) else str(exc)
        error_results = [
            DbCheckResult(
                check_id=spec.id or f"db_check_{idx + 1}",
                label=spec.label,
                query=cleaned_queries[idx],
                passed=False,
                engine=engine,
                error=err_msg,
            )
            for idx, spec in enumerate(checks)
        ]
        return error_results, "connection_error"
    except Exception as exc:  # noqa: BLE001 - isolate arbitrary DB driver connection errors
        err_msg = _sanitize_db_error(exc, dsn, masked, secrets=secret_tuple)
        error_results = [
            DbCheckResult(
                check_id=spec.id or f"db_check_{idx + 1}",
                label=spec.label,
                query=cleaned_queries[idx],
                passed=False,
                engine=engine,
                error=err_msg,
            )
            for idx, spec in enumerate(checks)
        ]
        return error_results, "connection_error"

    # 3. Execute each validated check with bound parameters and evaluate assertions.
    results: list[DbCheckResult] = []
    ctx = context or {}
    try:
        for idx, spec in enumerate(checks):
            check_id = spec.id or f"db_check_{idx + 1}"
            cleaned_sql = cleaned_queries[idx]
            started = time.perf_counter()
            try:
                params = resolve_check_params(
                    spec.params_template, ctx, query=cleaned_sql
                )
                columns, raw_rows = _execute_query_rows(
                    conn, engine=engine, cleaned_sql=cleaned_sql, params=params
                )
                truncated = len(raw_rows) > MAX_DB_ROWS
                capped_rows = raw_rows[:MAX_DB_ROWS]
                passed, expected_summary, actual_summary = evaluate_db_assertion(
                    spec, capped_rows, truncated=truncated
                )
                for secret in secret_tuple:
                    if secret in actual_summary:
                        actual_summary = actual_summary.replace(secret, REDACTED_DB_VALUE)
                # ponytail: an alias (`password AS p`) hides the source column. When the SQL names
                # a credential-like identifier that is not itself a result column (an alias, an
                # expression or just a filter), show no values at all. Assertions still run on the
                # real rows; tracing aliases exactly needs a SQL parser.
                mentioned = {t.lower() for t in re.findall(r"\w+", cleaned_sql) if is_sensitive_column(t)}
                mask_all = not mentioned <= {c.lower() for c in columns}
                col = (spec.column or "").strip()
                if mask_all and col and actual_summary.startswith(f"{col}="):
                    actual_summary = f"{col}={REDACTED_DB_VALUE}"
                sample_rows = [
                    dict.fromkeys(row, REDACTED_DB_VALUE)
                    if mask_all
                    else mask_row_values(row, secrets=secret_tuple)
                    for row in capped_rows[:MAX_SAMPLE_ROWS]
                ]
                results.append(
                    DbCheckResult(
                        check_id=check_id,
                        label=spec.label,
                        query=cleaned_sql,
                        passed=passed,
                        engine=engine,
                        row_count=len(capped_rows),
                        columns=columns,
                        sample_rows=sample_rows,
                        expected_summary=expected_summary,
                        actual_summary=actual_summary,
                        error=None,
                        duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    )
                )
            except Exception as exc:  # noqa: BLE001 - isolate per-check SQL/driver errors
                results.append(
                    DbCheckResult(
                        check_id=check_id,
                        label=spec.label,
                        query=cleaned_sql,
                        passed=False,
                        engine=engine,
                        error=_sanitize_db_error(
                            exc, dsn, masked, secrets=secret_tuple
                        ),
                        duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    )
                )
    finally:
        with suppress(Exception):
            conn.close()

    return results, "ok"
