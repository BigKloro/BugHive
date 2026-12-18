"""Offline unit tests for BugHive read-only Database Verification engine."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self
from uuid import UUID

import pytest

from app.core import config as config_mod
from app.core.config import Settings
from app.db_verify import (
    DB_STATEMENT_TIMEOUT_MS,
    MAX_DB_ROWS,
    MAX_SAMPLE_ROWS,
    REDACTED_DB_VALUE,
    DbCheckSpec,
    DbGuardrailError,
    detect_db_engine,
    evaluate_db_assertion,
    mask_dsn,
    mask_row_values,
    resolve_check_params,
    run_db_checks,
    test_db_connection,
    translate_named_params_to_pg,
    validate_readonly_sql,
)
from app.db_verify.runner import _connect_sqlite_readonly


def _create_sample_sqlite_db(db_path: Path) -> Path:
    """Create a populated local SQLite database for read-only verification tests."""
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                persona TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                api_key TEXT NOT NULL,
                card_cvv TEXT NOT NULL,
                bio TEXT,
                is_active INTEGER NOT NULL
            );

            CREATE TABLE orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                total_amount REAL NOT NULL,
                status TEXT NOT NULL,
                notes TEXT
            );

            CREATE TABLE audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            INSERT INTO users
                (username, persona, password_hash, api_key, card_cvv, bio, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "standard_user",
                "standard_user",
                "bcrypt$super_secret_hash",
                "sk_live_topsecret999",
                "842",
                "Customer order confirmed via RuntimeSecret42!",
                1,
            ),
        )
        conn.execute(
            """
            INSERT INTO users
                (username, persona, password_hash, api_key, card_cvv, bio, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "locked_out_user",
                "locked_out_user",
                "bcrypt$locked_hash",
                "sk_live_locked",
                "111",
                "   ",
                0,
            ),
        )
        conn.execute(
            """
            INSERT INTO orders (username, total_amount, status, notes)
            VALUES (?, ?, ?, ?)
            """,
            ("standard_user", 29.99, "PAID", "Order #1001 Confirmed"),
        )
        conn.executemany(
            "INSERT INTO audit_events (event_type) VALUES (?)",
            [(f"evt_{i}",) for i in range(65)],
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


# ---------------------------------------------------------------------------
# SQL Guardrail Tests
# ---------------------------------------------------------------------------


class TestValidateReadonlySql:
    def test_allows_select_cte_comments_trailing_semicolon_and_quoted_keywords(self) -> None:
        q1 = validate_readonly_sql("  SELECT id, status FROM orders WHERE status = 'PAID';  ")
        assert q1 == "SELECT id, status FROM orders WHERE status = 'PAID'"

        q2 = validate_readonly_sql(
            """
            -- Leading comment with DROP TABLE users
            WITH recent /* inline /* nested */ DELETE */ AS (
                SELECT id, notes FROM orders WHERE notes != 'DELETE -- keep /* ok */;'
            )
            SELECT id FROM recent; -- trailing comment
            """
        )
        assert q2.startswith("WITH recent")
        assert "'DELETE -- keep /* ok */;'" in q2
        assert not q2.endswith(";")

    def test_allows_escaped_single_quotes_containing_keywords(self) -> None:
        q = validate_readonly_sql(
            "SELECT * FROM orders WHERE notes = 'it''s a DELETE; DROP TABLE x'"
        )
        assert "'it''s a DELETE; DROP TABLE x'" in q

    @pytest.mark.parametrize(
        "unsafe_sql",
        [
            "",
            "   ",
            "-- only a comment",
            ";",
            "INSERT INTO users (username) VALUES ('evil')",
            "UPDATE users SET is_active = 0 WHERE id = 1",
            "DELETE FROM orders WHERE id = 1",
            "DROP TABLE users",
            "ALTER TABLE users ADD COLUMN x TEXT",
            "TRUNCATE TABLE orders",
            "CREATE TABLE hacked (id INT)",
            "REPLACE INTO users (id, username) VALUES (1, 'x')",
            "MERGE INTO orders USING src ON orders.id = src.id WHEN MATCHED THEN DELETE",
            "GRANT ALL ON users TO public",
            "REVOKE SELECT ON users FROM readonly_user",
            "COPY users TO '/tmp/out.csv'",
            "CALL dangerous_proc()",
            "DO $$ BEGIN PERFORM 1; END $$",
            "EXEC sp_executesql N'SELECT 1'",
            "EXECUTE stmt_name",
            "SET default_transaction_read_only = off",
            "ATTACH DATABASE '/tmp/other.db' AS other",
            "DETACH DATABASE other",
            "VACUUM",
            "REINDEX users",
            "PRAGMA table_info(users)",
            "LOAD 'evil.so'",
            "IMPORT FOREIGN SCHEMA public FROM SERVER s INTO local",
            "EXPLAIN ANALYZE SELECT * FROM users",
            "SELECT * INTO new_table FROM users",
            "SELECT 1; DROP TABLE users",
            "SELECT 1; SELECT 2;",
            "SELECT 1;;",
            "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
            "WITH u AS (UPDATE orders SET status = 'X' RETURNING *) SELECT * FROM u",
            "WITH c AS (SELECT 1) INSERT INTO orders VALUES (1)",
            "WITH c AS (VALUES (1)) TABLE c",
            "SELECT 'unterminated",
            "SELECT /* unterminated comment",
        ],
    )
    def test_rejects_unsafe_or_malformed_sql(self, unsafe_sql: str) -> None:
        with pytest.raises(DbGuardrailError):
            validate_readonly_sql(unsafe_sql)


# ---------------------------------------------------------------------------
# DSN Detection, Masking & Parameter Translation Tests
# ---------------------------------------------------------------------------


class TestDsnAndParams:
    @pytest.mark.parametrize(
        ("dsn", "expected"),
        [
            ("postgresql://readonly:pw@localhost:5432/app", "postgresql"),
            ("postgres://readonly:pw@db.internal/app", "postgresql"),
            ("sqlite:///storage/demo.sqlite", "sqlite"),
            ("sqlite:////tmp/demo.sqlite3", "sqlite"),
            ("sqlite://demo.db", "sqlite"),
            ("storage/demo.sqlite", "sqlite"),
            ("/tmp/sample.sqlite3", "sqlite"),
            ("local.db", "sqlite"),
        ],
    )
    def test_detect_db_engine_valid(self, dsn: str, expected: str) -> None:
        assert detect_db_engine(dsn) == expected

    @pytest.mark.parametrize(
        "bad_dsn",
        [
            "",
            "   ",
            "oracle://user:pass@localhost:1521/app",
            "http://example.com/demo.sqlite",
            "https://example.com/db",
            "sqlite:///",
            "postgresql://",
            "notes.txt",
            "file:demo.sqlite",
        ],
    )
    def test_detect_db_engine_rejects_unsupported(self, bad_dsn: str) -> None:
        with pytest.raises(DbGuardrailError):
            detect_db_engine(bad_dsn)

    def test_mask_dsn_hides_credentials_and_query_string(self) -> None:
        masked_pg = mask_dsn(
            "postgresql://readonly_user:s3cr3t@p@ss@localhost:5432/app?sslmode=require&password=leak"
        )
        assert masked_pg == f"postgresql://readonly_user:{REDACTED_DB_VALUE}@localhost:5432/app"
        assert "s3cr3t" not in masked_pg
        assert "leak" not in masked_pg
        assert "sslmode" not in masked_pg

        masked_sqlite_rel = mask_dsn("sqlite:///storage/demo.sqlite?mode=ro&token=secret")
        assert masked_sqlite_rel == "sqlite:///storage/demo.sqlite"
        assert "secret" not in masked_sqlite_rel

        masked_sqlite_deep = mask_dsn("sqlite:////home/alice/private/data/file.db")
        assert masked_sqlite_deep == "sqlite:///.../file.db"
        assert "alice" not in masked_sqlite_deep

    def test_translate_named_params_to_pg_preserves_casts_and_literals(self) -> None:
        sql = (
            "SELECT id::text, amount::numeric(10,2), ':literal', '12:30:00', "
            "'it''s :quoted', \"col:name\" "
            "FROM orders "
            "WHERE email = :email AND user_id = :user_id::int AND status IN (:s1, :s2)"
        )
        translated = translate_named_params_to_pg(sql)
        assert "id::text" in translated
        assert "amount::numeric(10,2)" in translated
        assert "':literal'" in translated
        assert "'12:30:00'" in translated
        assert "'it''s :quoted'" in translated
        assert '"col:name"' in translated
        assert "email = %(email)s" in translated
        assert "user_id = %(user_id)s::int" in translated
        assert "IN (%(s1)s, %(s2)s)" in translated

    def test_mask_row_values_redacts_columns_secrets_and_coerces_types(self) -> None:
        long_note = "A" * 190 + "SuperSecretToken!" + "B" * 40
        row: dict[str, Any] = {
            "id": 42,
            "active": True,
            "amount": Decimal("29.99"),
            "created_at": datetime(2026, 12, 15, 5, 30, tzinfo=UTC),
            "due_date": date(2026, 12, 31),
            "run_time": time(9, 15, 0),
            "trace_id": UUID("12345678-1234-5678-1234-567812345678"),
            "payload": b"raw-bytes-SuperSecretToken!",
            "password_hash": "hash123",
            "user_passwd": "pw123",
            "pwd": "pw",
            "client_secret": "sec",
            "session_token": "tok",
            "api_key": "k1",
            "apikey": "k2",
            "auth_key": "k3",
            "cvv": "999",
            "card_cvc": "888",
            "card_num": "4111",
            "card_number": "4111",
            "iban": "DE89",
            "ssn": "123-45-6789",
            "note": long_note,
            "missing": None,
        }
        masked = mask_row_values(row, secrets=("SuperSecretToken!",))

        # Verify JSON serializability
        dumped = json.dumps(masked)
        assert "SuperSecretToken!" not in dumped
        assert "hash123" not in dumped
        assert "4111" not in dumped

        for sensitive_col in (
            "password_hash",
            "user_passwd",
            "pwd",
            "client_secret",
            "session_token",
            "api_key",
            "apikey",
            "auth_key",
            "cvv",
            "card_cvc",
            "card_num",
            "card_number",
            "iban",
            "ssn",
        ):
            assert masked[sensitive_col] == REDACTED_DB_VALUE

        assert masked["id"] == 42
        assert masked["active"] is True
        assert masked["amount"] == pytest.approx(29.99)
        assert masked["created_at"] == "2026-12-15T05:30:00+00:00"
        assert masked["due_date"] == "2026-12-31"
        assert masked["run_time"] == "09:15:00"
        assert masked["trace_id"] == "12345678-1234-5678-1234-567812345678"
        assert masked["payload"] == f"raw-bytes-{REDACTED_DB_VALUE}"
        assert len(masked["note"]) <= 200
        assert masked["note"].endswith("...")
        assert masked["missing"] is None

    def test_resolve_check_params_blocks_password_and_autobinds_safe_context(self) -> None:
        ctx = {
            "login_username": "standard_user",
            "persona": "vip_persona",
            "test_id": "TC-001",
            "run_id": "run_abc",
            "password": "NEVER_EXPOSE_PASSWORD",
            "db_dsn": "postgresql://u:p@h/d",
        }
        resolved = resolve_check_params(
            {
                "u": "{{login_username}}",
                "pw_attempt": "{{password}}",
                "label": "{{test_id}}-{{run_id}}",
            },
            ctx,
            query="SELECT * FROM users WHERE username = :u AND persona = :persona",
        )
        assert resolved["u"] == "standard_user"
        assert resolved["persona"] == "vip_persona"
        assert resolved["label"] == "TC-001-run_abc"
        # Unsafe key `password` must never be substituted!
        assert resolved["pw_attempt"] == "{{password}}"
        assert "NEVER_EXPOSE_PASSWORD" not in str(resolved)


# ---------------------------------------------------------------------------
# Real Temporary SQLite Database Tests
# ---------------------------------------------------------------------------


class TestSqliteRunner:
    def test_sqlite_readonly_mode_and_query_only_pragma_enforced(self, tmp_path: Path) -> None:
        db_file = _create_sample_sqlite_db(tmp_path / "demo.sqlite")
        conn = _connect_sqlite_readonly(
            f"sqlite:///{db_file.name}",
            masked_target="sqlite:///demo.sqlite",
            project_root=tmp_path,
        )
        try:
            pragma_val = conn.execute("PRAGMA query_only").fetchone()[0]
            assert pragma_val == 1
            with pytest.raises(sqlite3.OperationalError):
                conn.execute("INSERT INTO audit_events (event_type) VALUES ('should_fail')")
        finally:
            conn.close()

    @pytest.mark.parametrize(
        "dsn",
        [
            r"\\attacker.example\share\x.db",
            "sqlite:///\\\\attacker.example\\share\\x.db",
            "sqlite:////" + "/attacker.example/share/x.db",
            r"\\?\UNC\attacker.example\share\x.db",
        ],
    )
    def test_sqlite_network_paths_rejected_before_any_file_access(
        self, dsn: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        touched: list[Path] = []

        def _record(path: Path, *_a: Any, **_k: Any) -> bool:
            touched.append(path)
            return False

        monkeypatch.setattr(Path, "exists", _record)
        monkeypatch.setattr(Path, "is_file", _record)
        res = test_db_connection(dsn)
        monkeypatch.undo()
        assert touched == []
        assert res.ok is False
        assert "local file" in res.detail

    def test_sqlite_dsn_needs_database_suffix(self, tmp_path: Path) -> None:
        _create_sample_sqlite_db(tmp_path / "Cookies")
        res = test_db_connection("sqlite:///Cookies", project_root=tmp_path)
        assert res.ok is False
        assert ".sqlite" in res.detail

    def test_test_db_connection_sqlite_valid_and_missing(self, tmp_path: Path) -> None:
        db_file = _create_sample_sqlite_db(tmp_path / "app.sqlite")

        ok_res = test_db_connection(f"sqlite:///{db_file.name}", project_root=tmp_path)
        assert ok_res.ok is True
        assert ok_res.engine == "sqlite"
        assert ok_res.masked_target == "sqlite:///app.sqlite"
        assert ok_res.latency_ms >= 0.0

        missing_res = test_db_connection("sqlite:///does_not_exist.sqlite", project_root=tmp_path)
        assert missing_res.ok is False
        assert missing_res.engine == "sqlite"
        assert "not found" in missing_res.detail.lower()

        bad_scheme = test_db_connection("oracle://u:secret@host/db")
        assert bad_scheme.ok is False
        assert bad_scheme.engine is None
        assert "secret" not in bad_scheme.detail
        assert "secret" not in bad_scheme.masked_target

    def test_aliased_sensitive_column_is_masked(self, tmp_path: Path) -> None:
        db_file = _create_sample_sqlite_db(tmp_path / "app.sqlite")
        spec = DbCheckSpec(
            id="alias",
            label="Aliased hash",
            query="SELECT password_hash AS h, username FROM users WHERE id = 1",
            assertion_type="field_equals",
            column="h",
            expected="bcrypt$super_secret_hash",
        )
        results, status = run_db_checks([spec], dsn=f"sqlite:///{db_file.name}", project_root=tmp_path)
        assert status == "ok"
        res = results[0]
        assert res.passed is True  # assertion still runs on the real value
        assert "super_secret" not in res.model_dump_json(exclude={"expected_summary"})
        assert res.actual_summary == f"h={REDACTED_DB_VALUE}"
        assert res.sample_rows == [{"h": REDACTED_DB_VALUE, "username": REDACTED_DB_VALUE}]

    def test_run_db_checks_all_assertion_types_and_param_binding(self, tmp_path: Path) -> None:
        db_file = _create_sample_sqlite_db(tmp_path / "shop.sqlite")
        dsn = f"sqlite:///{db_file.name}"
        context = {
            "login_username": "standard_user",
            "persona": "standard_user",
            "test_id": "TC-DB-1",
            "run_id": "run_1",
            "password": "RuntimeSecret42!",
        }

        checks = [
            # 1. row_count with {{login_username}} binding
            DbCheckSpec(
                id="chk_rc",
                label="Order row exists",
                query="SELECT id, total_amount, status FROM orders WHERE username = :user",
                params_template={"user": "{{login_username}}"},
                assertion_type="row_count",
                operator="==",
                expected="1",
            ),
            # 2. field_equals numeric tolerance (29.99 vs "29.990")
            DbCheckSpec(
                id="chk_eq_num",
                label="Order amount matches",
                query="SELECT total_amount FROM orders WHERE username = :login_username",
                assertion_type="field_equals",
                column="TOTAL_AMOUNT",  # case-insensitive lookup
                expected="29.990",
            ),
            # 3. field_equals boolean (SQLite 1 == "true")
            DbCheckSpec(
                id="chk_eq_bool",
                label="User is active",
                query=(
                    "SELECT is_active, password_hash, api_key, card_cvv, bio "
                    "FROM users WHERE persona = :persona"
                ),
                assertion_type="field_equals",
                column="is_active",
                expected="true",
            ),
            # 4. field_contains case-insensitive
            DbCheckSpec(
                id="chk_contains",
                label="Order notes confirmed",
                query="SELECT notes FROM orders WHERE username = :login_username",
                assertion_type="field_contains",
                column="notes",
                expected="confirmed",
            ),
            # 5. not_null pass
            DbCheckSpec(
                id="chk_not_null_pass",
                label="Order status populated",
                query="SELECT status FROM orders WHERE username = :login_username",
                assertion_type="not_null",
                column="status",
            ),
            # 6. not_null fail on whitespace-only string
            DbCheckSpec(
                id="chk_not_null_fail",
                label="Locked user bio populated",
                query="SELECT bio FROM users WHERE username = 'locked_out_user'",
                assertion_type="not_null",
                column="bio",
            ),
            # 7. no_rows pass
            DbCheckSpec(
                id="chk_no_rows_pass",
                label="No failed orders",
                query="SELECT id FROM orders WHERE status = 'FAILED'",
                assertion_type="no_rows",
            ),
            # 8. no_rows fail
            DbCheckSpec(
                id="chk_no_rows_fail",
                label="No paid orders",
                query="SELECT id FROM orders WHERE status = 'PAID'",
                assertion_type="no_rows",
            ),
        ]

        results, status = run_db_checks(
            checks,
            dsn=dsn,
            context=context,
            secrets=("RuntimeSecret42!",),
            project_root=tmp_path,
        )

        assert status == "ok"
        assert len(results) == len(checks)
        by_id = {r.check_id: r for r in results}

        assert by_id["chk_rc"].passed is True
        assert by_id["chk_rc"].row_count == 1
        assert by_id["chk_eq_num"].passed is True
        assert by_id["chk_eq_bool"].passed is True
        assert by_id["chk_contains"].passed is True
        assert by_id["chk_not_null_pass"].passed is True
        assert by_id["chk_not_null_fail"].passed is False
        assert by_id["chk_no_rows_pass"].passed is True
        assert by_id["chk_no_rows_fail"].passed is False

        # Sensitive columns and runtime secrets must be redacted in sample_rows
        user_sample = by_id["chk_eq_bool"].sample_rows[0]
        assert user_sample["password_hash"] == REDACTED_DB_VALUE
        assert user_sample["api_key"] == REDACTED_DB_VALUE
        assert user_sample["card_cvv"] == REDACTED_DB_VALUE
        assert "RuntimeSecret42!" not in str(user_sample["bio"])
        assert REDACTED_DB_VALUE in str(user_sample["bio"])

    def test_row_cap_sample_cap_and_truncated_assertions(self, tmp_path: Path) -> None:
        db_file = _create_sample_sqlite_db(tmp_path / "capped.sqlite")
        dsn = str(db_file)

        checks = [
            DbCheckSpec(
                id="ge_1",
                label="At least 1 audit event",
                query="SELECT id, event_type FROM audit_events",
                assertion_type="row_count",
                operator=">=",
                expected="1",
            ),
            DbCheckSpec(
                id="ge_50",
                label="At least 50 audit events",
                query="SELECT id, event_type FROM audit_events",
                assertion_type="row_count",
                operator=">=",
                expected="50",
            ),
            DbCheckSpec(
                id="eq_50_fails_when_truncated",
                label="Exactly 50 audit events",
                query="SELECT id, event_type FROM audit_events",
                assertion_type="row_count",
                operator="==",
                expected="50",
            ),
            DbCheckSpec(
                id="ne_50_passes_when_truncated",
                label="Not 50 audit events",
                query="SELECT id, event_type FROM audit_events",
                assertion_type="row_count",
                operator="!=",
                expected="50",
            ),
        ]
        results, status = run_db_checks(checks, dsn=dsn)
        assert status == "ok"
        by_id = {r.check_id: r for r in results}

        assert by_id["ge_1"].passed is True
        assert by_id["ge_1"].row_count == MAX_DB_ROWS
        assert len(by_id["ge_1"].sample_rows) == MAX_SAMPLE_ROWS
        assert "50+" in by_id["ge_1"].actual_summary

        assert by_id["ge_50"].passed is True
        assert by_id["eq_50_fails_when_truncated"].passed is False
        assert by_id["ne_50_passes_when_truncated"].passed is True

    def test_unsafe_query_returns_query_blocked_before_connecting(self) -> None:
        checks = [
            DbCheckSpec(
                id="bad_1",
                label="Attempt drop",
                query="DELETE FROM orders WHERE id = 1",
                assertion_type="no_rows",
            ),
        ]
        # Even with a non-existent DB path, guardrail rejection happens FIRST.
        results, status = run_db_checks(checks, dsn="sqlite:///nonexistent.sqlite")
        assert status == "query_blocked"
        assert len(results) == 1
        assert results[0].passed is False
        assert results[0].error is not None
        assert "guardrail" in results[0].error.lower()

    def test_missing_sqlite_file_returns_connection_error(self, tmp_path: Path) -> None:
        checks = [
            DbCheckSpec(
                id="c1",
                label="Ping",
                query="SELECT 1 AS ok",
                assertion_type="row_count",
                operator="==",
                expected="1",
            )
        ]
        results, status = run_db_checks(
            checks, dsn="sqlite:///missing.sqlite", project_root=tmp_path
        )
        assert status == "connection_error"
        assert len(results) == 1
        assert results[0].passed is False
        assert results[0].error is not None
        assert "not found" in results[0].error.lower()

    def test_evaluate_db_assertion_edge_cases(self) -> None:
        spec_missing_col = DbCheckSpec(
            label="Missing column",
            query="SELECT 1 AS a",
            assertion_type="field_equals",
            column="nonexistent",
            expected="1",
        )
        passed, _, actual = evaluate_db_assertion(spec_missing_col, [{"a": 1}])
        assert passed is False
        assert "not found" in actual.lower()

        spec_bool = DbCheckSpec(
            label="Bool check",
            query="SELECT true AS flag",
            assertion_type="field_equals",
            column="flag",
            expected="1",
        )
        passed_b, _, _ = evaluate_db_assertion(spec_bool, [{"flag": True}])
        assert passed_b is True


# ---------------------------------------------------------------------------
# Mocked PostgreSQL (`psycopg`) Tests
# ---------------------------------------------------------------------------


class _FakePgCursor:
    def __init__(self, executions: list[tuple[str, Any]], rows: list[tuple[Any, ...]]) -> None:
        self._executions = executions
        self._rows = rows
        self.description: list[tuple[str]] = [("order_id",), ("total",), ("password_hash",)]

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self._executions.append((sql, params))
        if sql.strip().upper() == "SELECT 1":
            self.description = [("?column?",)]

    def fetchone(self) -> tuple[int]:
        return (1,)

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        return self._rows[:size]


class _FakePgConnection:
    def __init__(self, executions: list[tuple[str, Any]], rows: list[tuple[Any, ...]]) -> None:
        self._executions = executions
        self._rows = rows
        self.closed = False

    def cursor(self) -> _FakePgCursor:
        return _FakePgCursor(self._executions, self._rows)

    def close(self) -> None:
        self.closed = True


class TestMockedPostgresRunner:
    def test_postgres_readonly_options_param_translation_and_checks(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        connect_calls: list[dict[str, Any]] = []
        executions: list[tuple[str, Any]] = []
        fake_rows: list[tuple[Any, ...]] = [
            (101, Decimal("49.500"), "pg_secret_hash"),
        ]
        created_conns: list[_FakePgConnection] = []

        def fake_connect(dsn: str, **kwargs: Any) -> _FakePgConnection:
            connect_calls.append({"dsn": dsn, **kwargs})
            conn = _FakePgConnection(executions, fake_rows)
            created_conns.append(conn)
            return conn

        monkeypatch.setitem(sys.modules, "psycopg", SimpleNamespace(connect=fake_connect))

        pg_dsn = "postgresql://readonly_user:TopSecretPG99!@db.internal:5432/shop?sslmode=require"
        conn_res = test_db_connection(pg_dsn)
        assert conn_res.ok is True
        assert conn_res.engine == "postgresql"
        assert conn_res.masked_target == (
            f"postgresql://readonly_user:{REDACTED_DB_VALUE}@db.internal:5432/shop"
        )
        assert "TopSecretPG99!" not in conn_res.detail
        assert connect_calls[0]["connect_timeout"] == 5
        assert connect_calls[0]["autocommit"] is True
        assert connect_calls[0]["options"] == (
            f"-c default_transaction_read_only=on -c statement_timeout={DB_STATEMENT_TIMEOUT_MS}"
        )
        assert created_conns[0].closed is True

        checks = [
            DbCheckSpec(
                id="pg_1",
                label="PG order total check",
                query=(
                    "SELECT order_id::text, total, password_hash FROM orders "
                    "WHERE email = :email AND notes LIKE '%shipped%'"
                ),
                params_template={"email": "{{login_username}}"},
                assertion_type="field_equals",
                column="total",
                expected="49.50",
            )
        ]
        results, status = run_db_checks(
            checks,
            dsn=pg_dsn,
            context={"login_username": "alice@example.com"},
        )
        assert status == "ok"
        assert len(results) == 1
        assert results[0].passed is True
        assert results[0].engine == "postgresql"
        assert results[0].sample_rows[0]["password_hash"] == REDACTED_DB_VALUE
        assert created_conns[-1].closed is True

        # Verify PG parameter translation preserved ::text and escaped literal % in LIKE
        executed_sql, executed_params = executions[-1]
        assert "order_id::text" in executed_sql
        assert "email = %(email)s" in executed_sql
        assert "LIKE '%%shipped%%'" in executed_sql
        assert executed_params == {"email": "alice@example.com"}

    def test_postgres_connection_error_redacts_password(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pg_dsn = "postgresql://ro:UltraSecretPass123@db.internal:5432/shop"

        def failing_connect(dsn: str, **kwargs: Any) -> Any:
            raise RuntimeError(f"Connection failed for {dsn} (pw=UltraSecretPass123)")

        monkeypatch.setitem(sys.modules, "psycopg", SimpleNamespace(connect=failing_connect))

        conn_res = test_db_connection(pg_dsn)
        assert conn_res.ok is False
        assert conn_res.engine == "postgresql"
        assert "UltraSecretPass123" not in conn_res.detail
        assert "UltraSecretPass123" not in conn_res.masked_target
        assert REDACTED_DB_VALUE in conn_res.detail

        results, status = run_db_checks(
            [DbCheckSpec(id="p1", label="Check", query="SELECT 1")],
            dsn=pg_dsn,
        )
        assert status == "connection_error"
        assert results[0].passed is False
        assert results[0].error is not None
        assert "UltraSecretPass123" not in results[0].error


# ---------------------------------------------------------------------------
# Settings DB Profile Config Tests
# ---------------------------------------------------------------------------


class TestSettingsDbProfiles:
    def test_db_profiles_json_and_env_vars_merge_and_mask(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Isolate .env lookup to tmp_path so local workspace .env cannot interfere
        monkeypatch.setattr(config_mod, "PROJECT_ROOT", tmp_path)
        (tmp_path / ".env").write_text(
            "DB_PROFILE_DOTENV_DB_URL=sqlite:///storage/from_dotenv.sqlite\n"
            "DB_PROFILE_STAGING_URL=postgresql://ro:dotenv_pw@old-host:5432/app\n",
            encoding="utf-8",
        )

        # Clear any existing DB_PROFILE_* env vars for clean test isolation
        for k in list(config_mod.os.environ):
            if k.startswith("DB_PROFILE_"):
                monkeypatch.delenv(k, raising=False)

        monkeypatch.setenv(
            "DB_PROFILE_STAGING_URL",
            "postgresql://readonly:EnvSecretPw99@staging.internal:5432/app?sslmode=require",
        )
        monkeypatch.setenv("DB_PROFILE_BLANK_URL", "   ")
        monkeypatch.setenv("DB_PROFILE_INVALID_URL", "oracle://user:pw@localhost/bad")

        settings = Settings(
            _env_file=None,
            db_profiles_json=json.dumps(
                {
                    "demo_sqlite": "sqlite:///storage/demo.sqlite",
                    "staging": "postgresql://ro:json_pw@json-host:5432/app",
                    "empty_one": "   ",
                }
            ),
        )

        raw_map = settings.get_db_profiles_map()
        assert raw_map["demo_sqlite"] == "sqlite:///storage/demo.sqlite"
        assert raw_map["dotenv_db"] == "sqlite:///storage/from_dotenv.sqlite"
        # Env var overrides .env and DB_PROFILES_JSON
        assert "staging.internal" in raw_map["staging"]
        assert "blank" not in raw_map
        assert "empty_one" not in raw_map

        public_profiles = settings.list_db_profiles_public()
        names = [p["name"] for p in public_profiles]
        assert names == ["demo_sqlite", "dotenv_db", "staging"]
        assert "invalid" not in names

        serialized = json.dumps(public_profiles)
        assert "EnvSecretPw99" not in serialized
        assert "dotenv_pw" not in serialized
        assert "json_pw" not in serialized

        staging_pub = next(p for p in public_profiles if p["name"] == "staging")
        assert staging_pub["engine"] == "postgresql"
        assert staging_pub["masked_target"] == (
            f"postgresql://readonly:{REDACTED_DB_VALUE}@staging.internal:5432/app"
        )

    def test_malformed_db_profiles_json_does_not_crash(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config_mod, "PROJECT_ROOT", tmp_path)
        for k in list(config_mod.os.environ):
            if k.startswith("DB_PROFILE_"):
                monkeypatch.delenv(k, raising=False)

        settings = Settings(_env_file=None, db_profiles_json="{not valid json")
        assert settings.get_db_profiles_map() == {}
        assert settings.list_db_profiles_public() == []
