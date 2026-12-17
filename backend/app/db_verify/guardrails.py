"""SQL safety guardrails, DSN validation/masking, and parameter translation for DB verification.

Enforces strict read-only verification guarantees:
- Only SQLite and PostgreSQL targets are supported
- Credentials and query strings are masked before logging or returning metadata
- Only single-statement SELECT / WITH ... SELECT queries are permitted
- All mutating, DDL, transaction/session-control, and multi-statement SQL constructs are rejected
- Sensitive columns and runtime secrets in returned rows are masked as [REDACTED]
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from datetime import date, datetime, time
from decimal import Decimal
from itertools import pairwise
from pathlib import PurePath
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from app.db_verify.schemas import DbEngine

MAX_DB_ROWS = 50
MAX_SAMPLE_ROWS = 5
DB_STATEMENT_TIMEOUT_MS = 5000
REDACTED_DB_VALUE = "[REDACTED]"
MAX_CELL_STR_LEN = 200

_SQLITE_FILE_SUFFIXES: tuple[str, ...] = (".sqlite", ".sqlite3", ".db")

_FORBIDDEN_SQL_KEYWORDS: frozenset[str] = frozenset(
    {
        "INSERT",
        "UPDATE",
        "DELETE",
        "DROP",
        "ALTER",
        "TRUNCATE",
        "CREATE",
        "REPLACE",
        "MERGE",
        "GRANT",
        "REVOKE",
        "COPY",
        "CALL",
        "DO",
        "EXEC",
        "EXECUTE",
        "SET",
        "ATTACH",
        "DETACH",
        "VACUUM",
        "REINDEX",
        "PRAGMA",
        "LOAD",
        "IMPORT",
        "EXPLAIN",
        "INTO",
        # MSSQL / MySQL server-side file and remote access
        "OPENROWSET",
        "OPENQUERY",
        "OPENDATASOURCE",
        "LOAD_FILE",
        "SHUTDOWN",
        "KILL",
        # T-SQL runs a second statement without any semicolon (`SELECT 1 WAITFOR ...`)
        "COMMIT",
        "ROLLBACK",
        "WAITFOR",
        "DBCC",
        "DENY",
        "RECONFIGURE",
        "WRITETEXT",
        "UPDATETEXT",
    }
)
# Plausible column names on their own, dangerous only as a pair.
_FORBIDDEN_SQL_PAIRS: frozenset[tuple[str, str]] = frozenset(
    {
        ("BACKUP", "DATABASE"),
        ("BACKUP", "LOG"),
        ("RESTORE", "DATABASE"),
        ("RESTORE", "LOG"),
        ("ENABLE", "TRIGGER"),
        ("DISABLE", "TRIGGER"),
    }
)

# Functions that write, run other SQL, touch server files/sessions, or stall the server.
# ponytail: denylist; a custom function can still have side effects, so use a SELECT-only DB account.
_FORBIDDEN_FUNCTION_RE = re.compile(
    r"^(?:pg_(?!typeof$|size_pretty$|get_\w+def$).*|lo_.*|dblink.*|xp_.*|sp_.*|sys_(?:exec|eval)"
    r"|set_config|nextval|setval|(?:query|cursor|table|schema|database)_to_xml\w*|ts_stat"
    r"|load_extension|readfile|writefile|edit|fts3_tokenizer"
    r"|sleep|benchmark|get_lock|release_lock|release_all_locks)$",
    re.IGNORECASE,
)
_FUNCTION_CALL_RE = re.compile(r"(?<!\w)(\w+)[\"`\]]?\s*\(")
_DOLLAR_QUOTE_RE = re.compile(r"\$\w*\$")

_SENSITIVE_COLUMN_PATTERNS: tuple[str, ...] = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "auth_key",
    "cvv",
    "cvc",
    "card_num",
    "card_number",
    "iban",
    "ssn",
)


class DbGuardrailError(ValueError):
    """Raised when a database DSN or SQL query violates read-only safety guardrails."""


def detect_db_engine(dsn: str) -> DbEngine:
    """Detect the engine for `dsn` (PostgreSQL, MySQL, SQL Server, SQLite), rejecting unsupported schemes."""
    if not isinstance(dsn, str) or not dsn.strip():
        raise DbGuardrailError("Database DSN cannot be empty.")

    cleaned = dsn.strip()
    lower = cleaned.lower()

    if "://" in cleaned:
        scheme = lower.split("://", 1)[0]
        if scheme in {"postgresql", "postgres"}:
            parsed = urlparse(cleaned)
            if not parsed.hostname and not parsed.path.strip("/"):
                raise DbGuardrailError("PostgreSQL DSN must specify a host or database name.")
            return "postgresql"
        if scheme in {"mssql", "sqlserver", "mysql"}:
            parsed = urlparse(cleaned)
            if not parsed.hostname:
                raise DbGuardrailError(f"{scheme} DSN must specify a host.")
            return "mysql" if scheme == "mysql" else "mssql"
        if scheme == "sqlite":
            rest = cleaned[len("sqlite://") :].split("#", 1)[0].split("?", 1)[0].strip()
            if not rest or rest == "/":
                raise DbGuardrailError("SQLite DSN must specify a database file path.")
            return "sqlite"
        raise DbGuardrailError(
            f"Unsupported database scheme '{scheme}'. Supported: postgresql, mysql, mssql/sqlserver, sqlite."
        )

    # Reject non-URL schemes (e.g. `mysql:foo.db`) while allowing Windows drive paths (`C:\...`).
    first_segment = cleaned.split("/", 1)[0].split("\\", 1)[0]
    is_win_drive = len(cleaned) >= 2 and cleaned[0].isalpha() and cleaned[1] == ":"
    if ":" in first_segment and not is_win_drive:
        raise DbGuardrailError(
            "Unsupported database DSN scheme. "
            "Use postgresql://..., sqlite:///..., or a local file path."
        )

    path_only = lower.split("#", 1)[0].split("?", 1)[0]
    if path_only.endswith(_SQLITE_FILE_SUFFIXES):
        return "sqlite"

    raise DbGuardrailError(
        "Unsupported database DSN. Use postgresql://..., sqlite:///..., "
        "or a .sqlite/.sqlite3/.db local file path."
    )


def _format_masked_sqlite_path(raw_path: str) -> str:
    normalized = raw_path.replace("\\", "/").strip()
    if not normalized:
        return "sqlite:///"
    parts = [p for p in PurePath(normalized).parts if p not in {"/", "\\", ""}]
    if not parts:
        return "sqlite:///"
    if len(parts) <= 2:
        return f"sqlite:///{'/'.join(parts)}"
    return f"sqlite:///.../{parts[-1]}"


def mask_dsn(dsn: str) -> str:
    """Mask passwords and query strings in a DSN so raw credentials are never exposed."""
    if not isinstance(dsn, str) or not dsn.strip():
        return ""

    cleaned = dsn.strip()
    base = cleaned.split("#", 1)[0].split("?", 1)[0]

    if "://" in base:
        scheme, rest = base.split("://", 1)
        scheme_lower = scheme.lower()
        if scheme_lower == "sqlite":
            # Strip leading slash from sqlite:///relative/path while preserving file name context.
            raw_path = rest.removeprefix("/")
            return _format_masked_sqlite_path(raw_path)

        authority, sep, path = rest.partition("/")
        path_part = f"/{path}" if sep else ""
        if "@" in authority:
            userinfo, hostport = authority.rsplit("@", 1)
            if ":" in userinfo:
                user = userinfo.split(":", 1)[0]
                masked_auth = f"{user}:{REDACTED_DB_VALUE}@{hostport}"
            else:
                masked_auth = f"{userinfo}@{hostport}"
        else:
            masked_auth = authority
        return f"{scheme_lower}://{masked_auth}{path_part}"

    return _format_masked_sqlite_path(base)


def _strip_sql_comments(query: str) -> str:
    """Strip `-- ...` and `/* ... */` SQL comments while preserving single-quoted literals."""
    out: list[str] = []
    n = len(query)
    i = 0

    while i < n:
        ch = query[i]

        # Single-quoted string literal (supports SQL `''` escape)
        if ch == "'":
            out.append(ch)
            i += 1
            closed = False
            while i < n:
                c = query[i]
                out.append(c)
                if c == "'":
                    if i + 1 < n and query[i + 1] == "'":
                        out.append(query[i + 1])
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise DbGuardrailError("Unterminated single-quoted string literal in SQL query.")
            continue

        # Double-quoted identifier (supports SQL `""` escape)
        if ch == '"':
            out.append(ch)
            i += 1
            closed = False
            while i < n:
                c = query[i]
                out.append(c)
                if c == '"':
                    if i + 1 < n and query[i + 1] == '"':
                        out.append(query[i + 1])
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise DbGuardrailError("Unterminated double-quoted identifier in SQL query.")
            continue

        # Line comment: -- ... \n
        if ch == "-" and i + 1 < n and query[i + 1] == "-":
            out.append(" ")
            i += 2
            while i < n and query[i] not in {"\n", "\r"}:
                i += 1
            continue

        # Block comment: /* ... */ (supports nesting)
        if ch == "/" and i + 1 < n and query[i + 1] == "*":
            out.append(" ")
            i += 2
            depth = 1
            while i < n and depth > 0:
                if query[i] == "/" and i + 1 < n and query[i + 1] == "*":
                    depth += 1
                    i += 2
                elif query[i] == "*" and i + 1 < n and query[i + 1] == "/":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            if depth != 0:
                raise DbGuardrailError("Unterminated block comment in SQL query.")
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def _blank_literals(sql: str) -> str:
    """Return `sql` with string literal contents removed, rejecting dialect-ambiguous quoting.

    The target engine is unknown here. Anything PostgreSQL, MySQL, SQL Server and SQLite would
    tokenize differently could hide live SQL inside what this scanner sees as a string.
    """
    if "\x00" in sql:
        raise DbGuardrailError("NUL characters are not allowed in SQL queries.")
    if "\\" in sql:  # an escape in MySQL and PostgreSQL E'' strings, a plain character elsewhere
        raise DbGuardrailError(
            "Backslashes are not allowed in SQL text. Pass the value as a bind parameter (:name)."
        )

    out: list[str] = []
    n = len(sql)
    i = 0
    in_bracket = False  # SQL Server [identifier], or a PostgreSQL array/subscript
    while i < n:
        ch = sql[i]
        if ch == "'":
            start = i
            i += 1
            while i < n and (sql[i] != "'" or sql[i + 1 : i + 2] == "'"):
                i += 2 if sql[i] == "'" else 1
            if i >= n:
                raise DbGuardrailError("Unterminated single-quoted string literal in SQL query.")
            i += 1
            if in_bracket and "]" in sql[start:i]:
                raise DbGuardrailError("Ambiguous quote inside [...] in SQL query.")
            out.append("''")
            continue
        if ch in {'"', "`"}:
            end = sql.find(ch, i + 1)
            if end < 0:
                raise DbGuardrailError("Unterminated quoted identifier in SQL query.")
            name = sql[i + 1 : end]
            if not re.fullmatch(r"[\w .$-]+", name) or "--" in name:
                raise DbGuardrailError(
                    "Quoted identifiers may contain only letters, digits, spaces and _ . $ -"
                )
            out.append(sql[i : end + 1])  # kept, so quoted function names are still checked
            i = end + 1
            continue
        if ch == "[":
            in_bracket = True
        elif ch == "]":
            if sql[i + 1 : i + 2] == "]":
                raise DbGuardrailError("']]' is not allowed in SQL queries.")
            in_bracket = False
        elif ch == "#" and re.search(r"[\r\n]", sql[i:]):
            # MySQL comment start; PostgreSQL JSON operators (#>>) are fine on the last line.
            raise DbGuardrailError("'#' must not be followed by another line in SQL queries.")
        elif ch == "$" and _DOLLAR_QUOTE_RE.match(sql, i):
            raise DbGuardrailError("Dollar-quoted strings are not allowed in SQL queries.")
        elif sql.startswith(("--", "/*", "*/"), i):
            raise DbGuardrailError("Ambiguous SQL comment marker in SQL query.")
        out.append(ch)
        i += 1
    return "".join(out)


def _scan_sql_tokens(sql: str) -> tuple[bool, list[str]]:
    """Return `(has_semicolon, uppercase_word_tokens)` for SQL already passed to `_blank_literals`."""
    tokens: list[str] = []
    has_semicolon = False
    n = len(sql)
    i = 0

    while i < n:
        ch = sql[i]

        if ch == ";":
            has_semicolon = True
            i += 1
            continue

        # Skip named bind parameter token `:param_name` (single leading colon, not `::`)
        if ch == ":":
            prev_ch = sql[i - 1] if i > 0 else ""
            next_ch = sql[i + 1] if i + 1 < n else ""
            if (
                prev_ch != ":"
                and not (prev_ch.isalnum() or prev_ch == "_")
                and (next_ch.isalpha() or next_ch == "_")
            ):
                i += 2
                while i < n and (sql[i].isalnum() or sql[i] == "_"):
                    i += 1
                continue
            i += 1
            continue

        if ch.isalpha() or ch == "_":
            start = i
            i += 1
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            tokens.append(sql[start:i].upper())
            continue

        i += 1

    return has_semicolon, tokens


def validate_readonly_sql(query: str) -> str:
    """Validate and normalize a read-only single-statement SELECT / WITH ... SELECT SQL query."""
    if not isinstance(query, str) or not query.strip():
        raise DbGuardrailError("SQL query cannot be empty.")

    stripped = _strip_sql_comments(query).strip()
    if not stripped:
        raise DbGuardrailError("SQL query is empty after stripping comments.")

    # Allow at most one trailing semicolon.
    if stripped.endswith(";"):
        stripped = stripped[:-1].rstrip()

    if not stripped:
        raise DbGuardrailError("SQL query cannot contain only a semicolon.")

    code = _blank_literals(stripped)
    has_semicolon, tokens = _scan_sql_tokens(code)
    if has_semicolon:
        raise DbGuardrailError(
            "Multiple SQL statements (embedded semicolons) are not allowed in read-only checks."
        )

    if not tokens:
        raise DbGuardrailError("SQL query contains no recognizable SQL statements.")

    first_token = tokens[0]
    if first_token not in {"SELECT", "WITH"}:
        raise DbGuardrailError(
            f"Only read-only SELECT or WITH ... SELECT queries are allowed (got '{first_token}')."
        )

    for token in tokens:
        if token in _FORBIDDEN_SQL_KEYWORDS:
            raise DbGuardrailError(
                f"Forbidden SQL keyword '{token}' is not allowed in read-only queries."
            )

    for pair in pairwise(tokens):
        if pair in _FORBIDDEN_SQL_PAIRS:
            raise DbGuardrailError(f"Forbidden SQL statement '{' '.join(pair)}'.")

    for func in _FUNCTION_CALL_RE.findall(code):
        if _FORBIDDEN_FUNCTION_RE.match(func):
            raise DbGuardrailError(f"Function '{func}' is not allowed in read-only queries.")

    if first_token == "WITH" and "SELECT" not in tokens[1:]:
        raise DbGuardrailError("CTE (WITH) query must contain a SELECT statement.")

    return stripped


def is_sensitive_column(column_name: str) -> bool:
    """Return True if a column name matches any sensitive credential/PII pattern."""
    lower = (column_name or "").strip().lower()
    return any(pattern in lower for pattern in _SENSITIVE_COLUMN_PATTERNS)


def _sanitize_cell_value(value: Any, ordered_secrets: tuple[str, ...]) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else str(value)

    if isinstance(value, (datetime, date, time)):
        text = value.isoformat()
    elif isinstance(value, UUID):
        text = str(value)
    elif isinstance(value, (bytes, bytearray, memoryview)):
        text = bytes(value).decode("utf-8", errors="replace")
    elif isinstance(value, str):
        text = value
    else:
        text = str(value)

    for secret in ordered_secrets:
        if secret in text:
            text = text.replace(secret, REDACTED_DB_VALUE)

    if len(text) > MAX_CELL_STR_LEN:
        text = text[: MAX_CELL_STR_LEN - 3] + "..."
    return text


def mask_row_values(
    row: dict[str, Any],
    *,
    secrets: Iterable[str] = (),
) -> dict[str, Any]:
    """Mask sensitive columns & runtime secrets and coerce values into JSON-safe primitives."""
    ordered_secrets = tuple(sorted({s for s in secrets if s}, key=len, reverse=True))
    masked: dict[str, Any] = {}
    for col, value in row.items():
        if is_sensitive_column(col):
            masked[col] = REDACTED_DB_VALUE
        else:
            masked[col] = _sanitize_cell_value(value, ordered_secrets)
    return masked


def extract_named_params(query: str) -> list[str]:
    """Extract unique `:param_name` placeholders outside string literals and `::` casts."""
    found: list[str] = []
    seen: set[str] = set()
    n = len(query)
    i = 0

    while i < n:
        ch = query[i]

        if ch == "'":
            i += 1
            while i < n:
                if query[i] == "'":
                    if i + 1 < n and query[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue

        if ch == '"':
            i += 1
            while i < n:
                if query[i] == '"':
                    if i + 1 < n and query[i + 1] == '"':
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue

        if ch == ":":
            prev_ch = query[i - 1] if i > 0 else ""
            next_ch = query[i + 1] if i + 1 < n else ""
            if (
                prev_ch != ":"
                and not (prev_ch.isalnum() or prev_ch == "_")
                and (next_ch.isalpha() or next_ch == "_")
            ):
                start = i + 1
                end = start + 1
                while end < n and (query[end].isalnum() or query[end] == "_"):
                    end += 1
                name = query[start:end]
                if name not in seen:
                    seen.add(name)
                    found.append(name)
                i = end
                continue

        i += 1

    return found


def translate_named_params_to_pg(query: str) -> str:
    """Convert `:param_name` to `%(param_name)s` outside quotes while preserving `::type` casts."""
    out: list[str] = []
    n = len(query)
    i = 0

    while i < n:
        ch = query[i]

        # Preserve single-quoted string literals verbatim
        if ch == "'":
            start = i
            i += 1
            while i < n:
                if query[i] == "'":
                    if i + 1 < n and query[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            out.append(query[start:i])
            continue

        # Preserve double-quoted identifiers verbatim
        if ch == '"':
            start = i
            i += 1
            while i < n:
                if query[i] == '"':
                    if i + 1 < n and query[i + 1] == '"':
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            out.append(query[start:i])
            continue

        # Convert `:param_name` only when NOT preceded by `:` or identifier char
        if ch == ":":
            prev_ch = query[i - 1] if i > 0 else ""
            next_ch = query[i + 1] if i + 1 < n else ""
            if (
                prev_ch != ":"
                and not (prev_ch.isalnum() or prev_ch == "_")
                and (next_ch.isalpha() or next_ch == "_")
            ):
                start = i + 1
                end = start + 1
                while end < n and (query[end].isalnum() or query[end] == "_"):
                    end += 1
                name = query[start:end]
                out.append(f"%({name})s")
                i = end
                continue

        out.append(ch)
        i += 1

    return "".join(out)
