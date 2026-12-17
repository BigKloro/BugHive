"""Quoting tricks and side-effect functions must not get past the read-only SQL guardrail."""

from __future__ import annotations

import pytest

from app.db_verify.guardrails import DbGuardrailError, validate_readonly_sql

BYPASSES = {
    "pg E-string": r"SELECT E'\''; DROP TABLE t; SELECT '",
    "mysql backslash": r"SELECT '\'', LOAD_FILE(0x2f) -- '",
    "pg dollar quote": "SELECT $$'$$; DROP TABLE t; SELECT $$'$$",
    "pg tagged dollar quote": "SELECT $a$'$a$; DROP TABLE t; SELECT $a$'$a$",
    "quote in double quotes": "SELECT 1 AS \"'\"; DROP TABLE t; SELECT 1 AS \"'\"",
    "quote in backticks": "SELECT 1 AS `'`, LOAD_FILE(0x2f), 1 AS `'`",
    "quote in brackets": "SELECT 1 AS ['] DROP TABLE t SELECT 1 AS [']",
    "escaped bracket": "SELECT 1 AS [a]]'] DROP TABLE t SELECT 1 AS [a]]']",
    "mysql hash comment": "SELECT 1 # '\n, LOAD_FILE(0x2f) # '",
    "mysql hash as json operator": "SELECT 1 #>> '\n, LOAD_FILE(0x2f) # '",
    "nul byte": "SELECT 1\x00",
    "tsql stacked waitfor": "SELECT 1 WAITFOR DELAY '00:01:00'",
    "tsql stacked backup": "SELECT 1 BACKUP DATABASE app TO DISK = 'x'",
    "set_config": "SELECT set_config('default_transaction_read_only', 'off', false)",
    "pg_read_file": "SELECT pg_read_file('/etc/passwd')",
    "pg_terminate_backend": "SELECT pg_terminate_backend(1)",
    "quoted function": "SELECT \"pg_read_file\" ('/etc/passwd')",
    "schema-qualified function": "SELECT pg_catalog.pg_sleep(60)",
    "query_to_xml": "SELECT query_to_xml('DELETE FROM t', true, true, '')",
    "dblink": "SELECT * FROM dblink('host=x', 'DELETE FROM t') AS r(a int)",
    "nextval": "SELECT nextval('order_seq')",
    "mysql sleep": "SELECT SLEEP(60)",
    "comment between name and paren": "SELECT pg_sleep/**/(60)",
}


@pytest.mark.parametrize("sql", BYPASSES.values(), ids=BYPASSES.keys())
def test_bypass_is_blocked(sql: str) -> None:
    with pytest.raises(DbGuardrailError):
        validate_readonly_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM users WHERE name = 'O''Brien; DROP TABLE x -- #'",
        "SELECT 'it''s [ok]' AS \"Order No.\" FROM t",
        "SELECT `order-id` FROM `shop`.`orders` WHERE note LIKE '%a%'",
        "SELECT [Order ID] FROM [dbo].[orders]",
        "SELECT ARRAY['a', 'b'], data['key'], tags[1] FROM t",
        "SELECT data #>> '{a,b}', data->>'x' FROM t",
        "SELECT id::text FROM t WHERE a = :a AND created_at > now() - interval '1 day'",
        "SELECT pg_typeof(id), count(*), coalesce(max(x), 0) FROM t",
        "SELECT backup, restore, sleep FROM pg_catalog.pg_tables",
        "SELECT 5 - 3, 4 / 2, 2 * 3 /* note */ FROM t -- done",
        "WITH a AS (SELECT 1 AS n)\nSELECT n\nFROM a;",
    ],
)
def test_legitimate_select_still_allowed(sql: str) -> None:
    assert validate_readonly_sql(sql)
