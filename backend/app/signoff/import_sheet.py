"""Spreadsheet (.xlsx/.xlsm/.csv) test case importer and template generator."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet
from pydantic import BaseModel, Field

from app.agents.schemas import Severity
from app.browser.api_logs import ApiCheckSpec, ApiJsonOperator, ApiMethodFilter
from app.db_verify import (
    DbCheckSpec,
    DbGuardrailError,
    ExecutionMode,
    validate_readonly_sql,
)
from app.rag.schemas import RequirementSpec

MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_SCANNED_ROWS = 5000
MAX_PARSED_CASES = 1000
MAX_SCANNED_COLS = 100
_HEADER_SCAN_LIMIT = 15
_MIN_HEADER_MATCHES = 2

ImportField = Literal[
    "test_id",
    "title",
    "navigation_goal",
    "expected_observable_assertion",
    "preconditions",
    "severity",
    "dimension",
    "persona",
    "source_req_ids",
    "status",
    "review_note",
    "execution_mode",
    "db_query",
    "db_expected",
    "api_check",
    "api_request",
]

_CORE_IMPORT_FIELDS: tuple[ImportField, ...] = (
    "test_id",
    "title",
    "navigation_goal",
    "expected_observable_assertion",
    "preconditions",
    "severity",
    "dimension",
    "persona",
    "source_req_ids",
    "status",
    "review_note",
)
_DB_IMPORT_FIELDS: tuple[ImportField, ...] = (
    "execution_mode",
    "db_query",
    "db_expected",
)
_API_IMPORT_FIELDS: tuple[ImportField, ...] = ("api_check", "api_request")
_IMPORT_FIELDS: tuple[ImportField, ...] = (
    *_CORE_IMPORT_FIELDS,
    *_DB_IMPORT_FIELDS,
    *_API_IMPORT_FIELDS,
)
_IMPORT_FIELD_SET: frozenset[str] = frozenset(_IMPORT_FIELDS)

_PREFERRED_SHEET_TIER1: tuple[str, ...] = ("test script", "test scripts", "testscript")
_PREFERRED_SHEET_TIER2: tuple[str, ...] = (
    "test cases",
    "test case",
    "testcases",
    "test_cases",
    "scenarios",
    "test scenarios",
    "sit",
    "uat",
)
_SKIP_SHEET_NAMES: frozenset[str] = frozenset(
    {
        "rtm",
        "defect list",
        "defects",
        "defect",
        "note",
        "notes",
        "summary",
        "cover",
        "legend",
        "instructions",
        "instruction",
        "readme",
    }
)

# Priority-ordered normalized synonyms for each ImportField (English + Indonesian).
_FIELD_SYNONYMS: dict[ImportField, tuple[str, ...]] = {
    "test_id": (
        "tc id",
        "test id",
        "test case id",
        "kode tc",
        "case id",
        "scenario id",
        "id tc",
        "id test",
        "id kasus uji",
        "tc no",
        "tc code",
        "no tc",
        "no kasus uji",
        "kode skenario",
        "kode pengujian",
        "code",
        "id",
    ),
    "title": (
        "title description",
        "title",
        "test title",
        "test case title",
        "test case",
        "judul",
        "skenario",
        "skenario pengujian",
        "judul tes",
        "judul pengujian",
        "judul kasus uji",
        "test scenario",
        "scenario",
        "test name",
        "case title",
        "case name",
        "nama skenario",
        "nama tes",
        "kasus uji",
        "test description",
        "description",
        "deskripsi",
        "summary",
        "name",
    ),
    "navigation_goal": (
        "test steps",
        "langkah pengujian",
        "navigation goal",
        "steps",
        "langkah",
        "langkah langkah",
        "langkah uji",
        "langkah tes",
        "test step",
        "step",
        "execution steps",
        "test procedure",
        "procedure",
        "prosedur pengujian",
        "prosedur",
        "actions",
        "action",
        "aksi",
        "tahapan",
        "cara uji",
        "repro steps",
        "steps to reproduce",
        "instructions",
        "user flow",
        "flow",
        "test script",
        "script",
    ),
    "expected_observable_assertion": (
        "expected result",
        "hasil yang diharapkan",
        "expected results",
        "expected observable assertion",
        "hasil diharapkan",
        "ekspektasi",
        "hasil ekspektasi",
        "hasil harapan",
        "expected outcome",
        "expected behavior",
        "expected behaviour",
        "expected output",
        "expected",
        "assertion",
        "pass criteria",
        "acceptance criteria",
        "kriteria berhasil",
        "verification",
        "hasil",
    ),
    "preconditions": (
        "precondition",
        "preconditions",
        "prasyarat",
        "prakondisi",
        "pre condition",
        "pre conditions",
        "prerequisite",
        "prerequisites",
        "kondisi awal",
        "syarat awal",
        "setup",
        "persiapan",
        "initial state",
        "test data",
        "data uji",
        "given",
    ),
    "severity": (
        "priority",
        "prioritas",
        "severity",
        "test priority",
        "case priority",
        "tingkat prioritas",
        "tingkat keparahan",
        "keparahan",
        "prio",
        "criticality",
        "risk",
        "impact",
        "level",
    ),
    "dimension": (
        "type",
        "dimension",
        "test type",
        "case type",
        "tipe",
        "jenis",
        "jenis pengujian",
        "category",
        "kategori",
        "pos neg",
        "positive negative",
        "positif negatif",
        "polarity",
        "modul",
        "fitur",
        "module",
        "feature",
        "area",
        "tags",
        "tag",
        "group",
    ),
    "persona": (
        "persona",
        "pengguna",
        "user role",
        "role",
        "peran pengguna",
        "peran",
        "actor",
        "aktor",
        "test user",
        "user type",
        "tipe pengguna",
        "user",
        "account",
        "profile",
    ),
    "source_req_ids": (
        "reference",
        "references",
        "referensi",
        "source req ids",
        "source req",
        "req id",
        "req ids",
        "req no",
        "requirement id",
        "requirement ids",
        "requirement",
        "requirements",
        "id kebutuhan",
        "kode kebutuhan",
        "nomor kebutuhan",
        "kode req",
        "kebutuhan",
        "traceability",
        "ref",
        "prd",
        "user story",
        "story",
        "jira",
        "ticket",
        "epic",
        "spec id",
        "spec",
        "acuan",
    ),
    "status": (
        "status",
        "execution status",
        "test status",
        "status pengujian",
        "status tes",
        "approved",
        "in scope",
        "scope",
        "include",
        "enabled",
        "active",
        "test result",
        "result",
        "keputusan",
        "state",
    ),
    "review_note": (
        "notes",
        "note",
        "catatan",
        "review note",
        "review notes",
        "catatan review",
        "catatan qa",
        "catatan sit",
        "comments",
        "comment",
        "komentar",
        "remarks",
        "remark",
        "keterangan",
        "qa notes",
        "sit notes",
        "additional notes",
        "observation",
        "observations",
        "memo",
    ),
    "execution_mode": (
        "execution mode",
        "mode eksekusi",
        "test mode",
        "mode pengujian",
        "mode",
    ),
    "db_query": (
        "db query",
        "sql query",
        "query db",
        "database query",
        "db sql",
        "verification query",
        "kueri db",
        "query sql",
        "sql",
    ),
    "db_expected": (
        "db expected",
        "expected db result",
        "expected db",
        "db expected result",
        "db assertion",
        "expected database result",
        "ekspektasi db",
        "hasil db",
        "hasil database",
    ),
    "api_check": (
        "api check",
        "api checks",
        "api assertion",
        "api assertions",
        "expected api",
        "cek api",
        "api contract",
        "validasi api",
    ),
    "api_request": (
        "api request",
        "api request body",
        "request body",
        "request payload",
        "api payload",
        "payload",
        "request api",
    ),
}

_DB_HEADER_TOKEN_RE = re.compile(r"\b(?:db|sql|database)\b")
_API_HEADER_TOKEN_RE = re.compile(r"\bapi\b")
_DB_NO_ROWS_RE = re.compile(r"(?i)^(?:no[_\s-]?rows?|empty|0\s*rows?|={1,2}\s*0|0)$")
_DB_ROW_COUNT_RE = re.compile(r"(?i)^(?:row[_\s]?count|rows?)?\s*(>=|<=|==|!=|>|<|=)\s*(\d+)$")
_DB_NOT_NULL_RE = re.compile(r"(?i)^([A-Za-z_][A-Za-z0-9_.]*)\s+(?:is\s+)?not\s+null$")
_DB_CONTAINS_RE = re.compile(r"(?i)^([A-Za-z_][A-Za-z0-9_.]*)\s+contains\s+(.+)$")
_DB_EQUALS_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*)\s*==?\s*(.+)$")

_API_METHOD_RE = re.compile(r"(?i)^(ANY|GET|POST|PUT|PATCH|DELETE)\s+(.+)$")
_API_STATUS_RE = re.compile(r"^(\d{3})(?:\s+(.*))?$")
_API_BAD_INT_STATUS_RE = re.compile(r"^\d+(?:\s+|$)")
_API_NOT_NULL_RE = re.compile(r"(?i)^([$\w.\[\]-]+)\s+(?:is\s+)?(?:not_null|not\s+null)$")
_API_EXISTS_RE = re.compile(r"(?i)^([$\w.\[\]-]+)\s+exists$")
_API_NOT_EXISTS_RE = re.compile(r"(?i)^([$\w.\[\]-]+)\s+(?:not_exists|not\s+exists|does\s+not\s+exist)$")
_API_CONTAINS_RE = re.compile(r"(?i)^([$\w.\[\]-]+)\s+contains\s+(.+)$")
_API_EQUALS_KW_RE = re.compile(r"(?i)^([$\w.\[\]-]+)\s+equals\s+(.+)$")
_API_EQUALS_OP_RE = re.compile(r"^([$\w.\[\]-]+)\s*==?\s*(.+)$")

_POS_NEG_HEADERS: frozenset[str] = frozenset(
    {"pos neg", "positive negative", "positif negatif", "polarity"}
)

_IGNORED_FUZZY_HEADERS: frozenset[str] = frozenset(
    {
        "feature priority",
        "tested by",
        "tester",
        "executed by",
        "execution date",
        "actual result",
        "actual",
        "hasil aktual",
        "created by",
        "author",
        "assignee",
        "defect",
        "defect id",
        "bug id",
    }
)

_UNAPPROVED_EXACT_STATUSES: frozenset[str] = frozenset(
    {
        "drop",
        "dropped",
        "skip",
        "skipped",
        "out of scope",
        "out-of-scope",
        "oos",
        "deprecated",
        "false",
        "no",
        "excluded",
        "exclude",
        "disabled",
        "inactive",
        "cancelled",
        "canceled",
        "obsolete",
        "tidak",
        "lewati",
        "dilewati",
        "batal",
    }
)
_UNAPPROVED_PHRASES: tuple[str, ...] = ("out of scope", "deprecated", "dropped", "skipped")

_SECTION_REQ_DIVIDER_RE = re.compile(
    r"^--\s*([A-Za-z0-9][A-Za-z0-9._-]{1,40})\s*[:\-–—]\s*(.+?)\s*--$"
)
_SECTION_GENERIC_DIVIDER_RE = re.compile(r"^--\s*(.+?)\s*--$")
_EXPLICIT_REQ_ID_RE = re.compile(
    r"\b((?:REQ|PRD|US|SPEC|VAL|POL|FR|NFR|FEAT|EPIC|STORY|JIRA|BR|UR|SR)"
    r"-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b",
    re.IGNORECASE,
)
_REQ_BASE_RE = re.compile(
    r"^(?:REQ|PRD|US|SPEC|VAL|POL|FR|NFR|FEAT|EPIC|STORY|JIRA|BR|UR|SR)"
    r"-[A-Z0-9]+(?:-[A-Z0-9]+)*$",
    re.IGNORECASE,
)
_JIRA_KEY_RE = re.compile(r"^([A-Z][A-Z0-9]{1,9})-\d+$")
_TC_PREFIX_ONLY_RE = re.compile(
    r"^(?:TC|HP|NEG|EDGE|GEN)(?:-[A-Z0-9]+)*-\d+$",
    re.IGNORECASE,
)
_TC_TRAILING_SEQ_RE = re.compile(r"-(\d{2,3})$")
_PAREN_REF_RE = re.compile(r"^[A-Za-z0-9_.-]+\s*\(([^()]+)\)\s*$")
_PRECONDITION_LINE_RE = re.compile(
    r"^(?:1[.)]\s*)?(?:precondition|prasyarat)\s*:\s*(.+)$",
    re.IGNORECASE,
)
_STEP_TWO_PREFIX_RE = re.compile(r"^2[.)]\s+")

_PASSWORD_LITERAL_RE = re.compile(
    r"(?i)(?:\bsecret_sauce\b|"
    r"\b(?:password|passwd|pass|pwd|kata\s+sandi|sandi)\s*(?::|=|\bis\b)\s*"
    r"(?![\"']?\[?redacted\]?)(?!<[^>]+>)(?!\{\{[^}]+\}\})(?!\$\{[^}]+\})(?!\*+)"
    r"(?!(?:empty|blank|invalid|wrong|valid|required|field|input|page|reset|error|must|should|"
    r"missing|masked|hidden|incorrect|expired|not)\b)"
    r"[\"']?([^\s\"',;]{3,})[\"']?)"
)

_TEMPLATE_HEADERS: tuple[str, ...] = (
    "TC ID",
    "Title / Description",
    "Pos/Neg",
    "Priority",
    "Type",
    "Persona",
    "Precondition",
    "Test Steps",
    "Expected Result",
    "Status",
    "Notes",
    "Reference",
)


class SheetImportError(Exception):
    """Structured error raised when a spreadsheet cannot be validated or parsed."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


class ImportPreviewCase(BaseModel):
    """Normalized test case row produced by spreadsheet import preview."""

    row_number: int
    test_id: str
    dimension: str
    category: str = ""
    title: str
    severity: Severity
    persona: str
    preconditions: str = ""
    navigation_goal: str = ""
    expected_observable_assertion: str = ""
    source_req_ids: list[str] = Field(default_factory=list)
    approved: bool = True
    imported_status: str = ""
    review_note: str = ""
    execution_mode: ExecutionMode = "ui"
    db_checks: list[DbCheckSpec] = Field(default_factory=list)
    api_checks: list[ApiCheckSpec] = Field(default_factory=list)
    valid: bool = True
    issues: list[str] = Field(default_factory=list)


class ImportStats(BaseModel):
    """Deterministic row counts for a parsed spreadsheet preview."""

    total_rows: int
    valid_count: int
    invalid_count: int
    approved_count: int
    skipped_count: int


class ImportPreviewResult(BaseModel):
    """Structured preview returned before committing imported test cases to a run."""

    source_type: Literal["excel", "csv", "google_drive"]
    source_name: str
    source_url: str | None = None
    auth_mode: Literal["oauth", "service_account", "public_link"] | None = None
    available_sheets: list[str]
    selected_sheet: str
    header_row: int
    detected_headers: list[str]
    column_mapping: dict[str, str | None]
    test_cases: list[ImportPreviewCase]
    requirements: list[RequirementSpec]
    warnings: list[str]
    stats: ImportStats


def _cell_to_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return text.strip()


def _normalize_header(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    return re.sub(r"\s+", " ", cleaned)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _detect_delimiter(text: str) -> str:
    sample_lines = [ln for ln in text.splitlines() if ln.strip()][:20]
    sample = "\n".join(sample_lines)[:8192]
    if not sample:
        return ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        if dialect.delimiter in {",", ";", "\t"}:
            return dialect.delimiter
    except csv.Error:
        pass
    first = sample_lines[0]
    counts = {sep: first.count(sep) for sep in (",", ";", "\t")}
    best_sep = max(counts, key=lambda k: counts[k])
    return best_sep if counts[best_sep] > 0 else ","


def _decode_csv(raw_bytes: bytes) -> str:
    try:
        return raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw_bytes.decode("latin-1")


def _load_csv_rows(raw_bytes: bytes) -> tuple[list[list[str]], bool]:
    text = _decode_csv(raw_bytes)
    if not text.strip():
        raise SheetImportError(400, "CSV file contains no data.")
    delimiter = _detect_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    rows: list[list[str]] = []
    truncated = False
    for row in reader:
        if len(rows) >= MAX_SCANNED_ROWS:
            if any(cell.strip() for cell in row):
                truncated = True
                break
            continue
        cleaned = [cell.replace("\r\n", "\n").replace("\r", "\n").strip() for cell in row]
        rows.append(cleaned[:MAX_SCANNED_COLS])
    return rows, truncated


def _extract_sheet_grid(
    ws: Worksheet,
    *,
    max_rows: int = MAX_SCANNED_ROWS,
) -> tuple[list[list[str]], set[int], set[tuple[int, int]], bool]:
    """Read worksheet into 0-based row grid with vertical-merge propagation."""
    total_rows = ws.max_row or 0
    total_cols = min(ws.max_column or 0, MAX_SCANNED_COLS)
    if total_rows == 0 or total_cols == 0:
        return [], set(), set(), False

    scan_rows = min(total_rows, max_rows)
    truncated = False
    if total_rows > max_rows:
        check_end = min(total_rows, max_rows + 50)
        for extra_row in ws.iter_rows(
            min_row=max_rows + 1,
            max_row=check_end,
            min_col=1,
            max_col=total_cols,
            values_only=True,
        ):
            if any(_cell_to_str(v) for v in extra_row):
                truncated = True
                break

    grid: list[list[str]] = []
    for raw_row in ws.iter_rows(
        min_row=1,
        max_row=scan_rows,
        min_col=1,
        max_col=total_cols,
        values_only=True,
    ):
        grid.append([_cell_to_str(val) for val in raw_row])

    horizontal_merge_rows: set[int] = set()
    vertical_merges: list[tuple[int, int, int]] = []

    for rng in ws.merged_cells.ranges:
        col_span = rng.max_col - rng.min_col + 1
        row_span = rng.max_row - rng.min_row + 1
        if col_span >= 4:
            for r in range(rng.min_row, min(rng.max_row, scan_rows) + 1):
                horizontal_merge_rows.add(r)
        elif row_span > 1 and rng.min_col <= total_cols:
            vertical_merges.append((rng.min_row, min(rng.max_row, scan_rows), rng.min_col))

    merged_continuation_cells: set[tuple[int, int]] = set()
    for min_r, max_r, col in vertical_merges:
        if min_r > scan_rows or min_r in horizontal_merge_rows:
            continue
        top_val = grid[min_r - 1][col - 1]
        if not top_val:
            continue
        for r in range(min_r + 1, max_r + 1):
            if r in horizontal_merge_rows:
                continue
            grid[r - 1][col - 1] = top_val
            merged_continuation_cells.add((r, col))

    return grid, horizontal_merge_rows, merged_continuation_cells, truncated


def _deduplicate_headers(raw_cells: list[str]) -> tuple[list[str], set[int]]:
    """Build unique, non-empty header labels and track synthetic placeholder indices."""
    last_non_empty = -1
    for idx, val in enumerate(raw_cells):
        if val.strip():
            last_non_empty = idx
    if last_non_empty < 0:
        return [], set()

    headers: list[str] = []
    blank_indices: set[int] = set()
    seen_counts: dict[str, int] = {}
    for idx in range(last_non_empty + 1):
        cleaned = re.sub(r"\s+", " ", raw_cells[idx]).strip()
        if not cleaned:
            cleaned = f"Column {idx + 1}"
            blank_indices.add(idx)
        count = seen_counts.get(cleaned, 0) + 1
        seen_counts[cleaned] = count
        if count > 1:
            candidate = f"{cleaned} ({count})"
            while candidate in seen_counts:
                count += 1
                candidate = f"{cleaned} ({count})"
            seen_counts[candidate] = 1
            headers.append(candidate)
        else:
            headers.append(cleaned)
    return headers, blank_indices


def _match_headers(
    headers: list[str],
    blank_indices: set[int] | None = None,
) -> tuple[dict[str, str | None], int]:
    """Match detected headers against English + Indonesian synonyms for all 11 fields."""
    blanks = blank_indices or set()
    norm_headers: list[tuple[int, str, str]] = [
        (idx, h, _normalize_header(h))
        for idx, h in enumerate(headers)
        if idx not in blanks and h.strip()
    ]
    mapping: dict[str, str | None] = {field: None for field in _IMPORT_FIELDS}
    used_indices: set[int] = set()

    # Pass 1: exact normalized match in synonym priority order.
    for field in _IMPORT_FIELDS:
        for syn in _FIELD_SYNONYMS[field]:
            matched = next(
                (
                    (idx, h)
                    for idx, h, norm in norm_headers
                    if idx not in used_indices and norm == syn
                ),
                None,
            )
            if matched is not None:
                mapping[field] = matched[1]
                used_indices.add(matched[0])
                break

    # Pass 2: word-boundary containment for descriptive headers (e.g. "Priority (P1-P4)").
    for field in _IMPORT_FIELDS:
        if mapping[field] is not None:
            continue
        for syn in _FIELD_SYNONYMS[field]:
            if len(syn) < 4:
                continue
            if field == "execution_mode" and syn == "mode":
                continue
            pattern = re.compile(rf"\b{re.escape(syn)}\b")
            matched = next(
                (
                    (idx, h)
                    for idx, h, norm in norm_headers
                    if idx not in used_indices
                    and len(norm) <= 60
                    and norm not in _IGNORED_FUZZY_HEADERS
                    and not (
                        field in ("expected_observable_assertion", "navigation_goal")
                        and (
                            _DB_HEADER_TOKEN_RE.search(norm)
                            or _API_HEADER_TOKEN_RE.search(norm)
                        )
                    )
                    and pattern.search(norm)
                ),
                None,
            )
            if matched is not None:
                mapping[field] = matched[1]
                used_indices.add(matched[0])
                break

    score = sum(1 for val in mapping.values() if val is not None)
    return mapping, score


def _detect_header_row(
    grid: list[list[str]],
    horizontal_merge_rows: set[int],
) -> tuple[int, list[str], dict[str, str | None], bool]:
    """Scan rows 1..15 to locate the header row with the highest synonym match score."""
    scan_limit = min(len(grid), _HEADER_SCAN_LIMIT)
    best_row = 0
    best_score = 0
    best_headers: list[str] = []
    best_mapping: dict[str, str | None] = {f: None for f in _IMPORT_FIELDS}

    for r_idx in range(scan_limit):
        row_num = r_idx + 1
        if row_num in horizontal_merge_rows:
            continue
        headers, blanks = _deduplicate_headers(grid[r_idx])
        if not headers:
            continue
        mapping, score = _match_headers(headers, blanks)
        if score > best_score:
            best_score = score
            best_row = row_num
            best_headers = headers
            best_mapping = mapping

    if best_score >= _MIN_HEADER_MATCHES and best_row > 0:
        return best_row, best_headers, best_mapping, True

    # Fallback: first non-empty non-banner row (or first non-empty row overall).
    for allow_banner in (False, True):
        for r_idx in range(scan_limit):
            row_num = r_idx + 1
            if not allow_banner and row_num in horizontal_merge_rows:
                continue
            headers, blanks = _deduplicate_headers(grid[r_idx])
            if headers:
                mapping, _ = _match_headers(headers, blanks)
                return row_num, headers, mapping, False

    return 1, [], {f: None for f in _IMPORT_FIELDS}, False


def _select_excel_sheet(wb: Workbook, requested_name: str | None) -> str:
    names = list(wb.sheetnames)
    if not names:
        raise SheetImportError(400, "Excel workbook contains no worksheets.")

    if requested_name is not None:
        if requested_name in names:
            return requested_name
        lowered = requested_name.strip().lower()
        ci_matches = [n for n in names if n.strip().lower() == lowered]
        if len(ci_matches) == 1:
            return ci_matches[0]
        available = ", ".join(names)
        raise SheetImportError(
            400,
            f"Sheet '{requested_name}' not found. Available sheets: {available}.",
        )

    if len(names) == 1:
        return names[0]

    for tier in (_PREFERRED_SHEET_TIER1, _PREFERRED_SHEET_TIER2):
        for target in tier:
            for name in names:
                if name.strip().lower() == target:
                    return name

    candidates = [n for n in names if n.strip().lower() not in _SKIP_SHEET_NAMES]
    if not candidates:
        candidates = names

    best_name = candidates[0]
    best_score = -1
    for name in candidates:
        ws = wb[name]
        grid, horiz_rows, _, _ = _extract_sheet_grid(ws, max_rows=_HEADER_SCAN_LIMIT)
        _, _, mapping, confident = _detect_header_row(grid, horiz_rows)
        score = sum(1 for v in mapping.values() if v is not None)
        if score > best_score and (confident or best_score < 0):
            best_score = score
            best_name = name
    return best_name


def _scan_rtm_sheet(wb: Workbook) -> dict[str, str]:
    """Scan BugHive `RTM` sheet (row 27+, cols A & B) for requirement IDs and titles."""
    rtm_name = next((n for n in wb.sheetnames if n.strip().lower() == "rtm"), None)
    if rtm_name is None:
        return {}
    ws = wb[rtm_name]
    max_r = min(ws.max_row or 0, 500)
    if max_r < 27:
        return {}

    reqs: dict[str, str] = {}
    for r in range(27, max_r + 1):
        req_id = _cell_to_str(ws.cell(row=r, column=1).value)
        raw_title = _cell_to_str(ws.cell(row=r, column=2).value)
        if not req_id and not raw_title:
            continue
        if not req_id:
            continue
        if req_id.upper() == "GEN-01" or req_id.lower() in {"req no", "total", "summary"}:
            continue
        title = raw_title
        for sep in (" - ", " – ", " — ", ": "):
            prefix = f"{req_id}{sep}"
            if title.lower().startswith(prefix.lower()):
                title = title[len(prefix) :].strip()
                break
        reqs[req_id] = title or req_id
    return reqs


def _apply_column_mapping_override(
    auto_mapping: dict[str, str | None],
    override: dict[str, str | None] | None,
    detected_headers: list[str],
    warnings: list[str],
) -> tuple[dict[str, str | None], bool]:
    """Apply optional user column_mapping overrides; return (mapping, dimension_overridden)."""
    effective: dict[str, str | None] = {f: auto_mapping.get(f) for f in _IMPORT_FIELDS}
    if not override:
        return effective, False

    header_lookup = {h.lower(): h for h in detected_headers}
    header_set = set(detected_headers)
    dimension_overridden = "dimension" in override

    for field, raw_target in override.items():
        if field not in _IMPORT_FIELD_SET:
            continue
        if raw_target is None or not str(raw_target).strip():
            effective[field] = None
            continue
        target = str(raw_target).strip()
        if target in header_set:
            effective[field] = target
        elif target.lower() in header_lookup:
            effective[field] = header_lookup[target.lower()]
        else:
            effective[field] = None
            warnings.append(
                f"Column mapping for '{field}' referenced unknown header '{target}' "
                "and was ignored."
            )
    return effective, dimension_overridden


def _parse_section_divider(
    row: list[str],
    row_num: int,
    horizontal_merge_rows: set[int],
    step_col: int | None,
    expected_col: int | None,
) -> tuple[bool, str | None, str]:
    """Detect BugHive `-- REQ-ID: Title --` or horizontal merged banner divider rows."""
    is_horiz = row_num in horizontal_merge_rows
    first_non_empty = next((c.strip() for c in row if c.strip()), "")
    if not first_non_empty:
        return False, None, ""

    m_req = _SECTION_REQ_DIVIDER_RE.match(first_non_empty)
    if m_req:
        req_id = m_req.group(1).strip()
        title = m_req.group(2).strip()
        if req_id.upper() == "GEN-01":
            return True, None, title
        return True, req_id, title

    if is_horiz:
        m_id = _EXPLICIT_REQ_ID_RE.search(first_non_empty)
        if m_id:
            req_id = m_id.group(1).strip().upper()
            if req_id == "GEN-01":
                return True, None, first_non_empty
            clean_title = first_non_empty.strip("-–— \t")
            for sep in (":", " - ", " – ", " — "):
                prefix = f"{req_id}{sep}"
                if clean_title.upper().startswith(prefix):
                    clean_title = clean_title[len(prefix) :].strip()
                    break
            return True, req_id, clean_title or req_id
        return True, None, first_non_empty.strip("-–— \t")

    m_gen = _SECTION_GENERIC_DIVIDER_RE.match(first_non_empty)
    if m_gen:
        has_steps = step_col is not None and step_col < len(row) and bool(row[step_col].strip())
        has_exp = (
            expected_col is not None
            and expected_col < len(row)
            and bool(row[expected_col].strip())
        )
        if not has_steps and not has_exp:
            inner = m_gen.group(1).strip()
            m_id = _EXPLICIT_REQ_ID_RE.search(inner)
            if m_id and m_id.group(1).upper() != "GEN-01":
                return True, m_id.group(1).upper(), inner
            return True, None, inner

    return False, None, ""


def _normalize_severity(raw: str) -> Severity:
    low = _normalize_header(raw)
    if not low:
        return "high"
    if re.search(r"\b(?:p1|critical|blocker|s1|sev1|kritis)\b", low):
        return "critical"
    if re.search(r"\b(?:p2|high|tinggi|s2|sev2|major)\b", low):
        return "high"
    if re.search(r"\b(?:p3|medium|normal|sedang|med|s3|sev3)\b", low):
        return "medium"
    if re.search(r"\b(?:p4|low|minor|rendah|trivial|s4|sev4)\b", low):
        return "low"
    return "high"


def _normalize_dimension(primary: str, pos_neg_hint: str = "") -> str:
    p = _normalize_header(primary)
    h = _normalize_header(pos_neg_hint)

    # 1. Explicit dimension / type hints take precedence.
    if p:
        if re.search(r"\b(?:edge boundary|edge|boundary|batas)\b", p):
            return "edge_boundary"
        if re.search(r"\b(?:negative auth|negative|negatif|auth|security|keamanan)\b", p):
            return "negative_auth"
        if re.search(r"\b(?:happy path|positive|positif)\b", p):
            return "happy_path"
        if re.search(r"\bmanual\b", p):
            return "manual"

    # 2. Secondary Pos/Neg hint refines generic types like "Functional".
    if h:
        if re.search(r"\b(?:edge|boundary)\b", h):
            return "edge_boundary"
        if re.search(r"\b(?:negative|negatif|neg)\b", h):
            return "negative_auth"
        if re.search(r"\b(?:positive|positif|pos)\b", h):
            return "happy_path"
        if re.search(r"\bmanual\b", h):
            return "manual"

    # 3. Broader functional/smoke/happy tokens in primary column.
    if p:
        if re.search(r"\b(?:functional|fungsional|happy|smoke|sanity|pos)\b", p):
            return "happy_path"
        if re.search(r"\bneg\b", p):
            return "negative_auth"

    return "imported"


_DIMENSION_ONLY_TOKENS: frozenset[str] = frozenset(
    {
        "happy path",
        "edge boundary",
        "negative auth",
        "positive",
        "negative",
        "positif",
        "negatif",
        "pos",
        "neg",
        "manual",
        "imported",
    }
)


def _normalize_category(raw_type: str) -> str:
    """Preserve meaningful test category/type labels (e.g. Functional, Integration, Security)."""
    cleaned = re.sub(r"\s+", " ", (raw_type or "").strip())
    if not cleaned:
        return ""
    norm = _normalize_header(cleaned)
    if not norm or norm in _DIMENSION_ONLY_TOKENS:
        return ""
    return cleaned[:60]


def _normalize_imported_status(raw_status: str) -> str:
    """Normalize common spreadsheet execution status labels for import filtering."""
    cleaned = re.sub(r"\s+", " ", (raw_status or "").strip())
    if not cleaned:
        return ""
    norm = _normalize_header(cleaned)
    if norm in {"passed", "pass", "ok", "lulus", "berhasil"}:
        return "Passed"
    if norm in {"failed", "fail", "gagal", "bug", "defect"}:
        return "Failed"
    if norm in {"not tested", "not run", "untested", "pending", "todo", "to do", "belum diuji"}:
        return "Not Tested"
    if norm in {"blocked", "block", "terblokir"}:
        return "Blocked"
    if not _normalize_approved(cleaned):
        return "Drop"
    return cleaned[:40]


def _token_in_text(token: str, text: str) -> bool:
    if not token or not text:
        return False
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", text, re.IGNORECASE))


def _resolve_canonical_story_ids(
    *,
    tc_req_id: str | None,
    active_req_id: str | None,
    active_div_title: str,
    ref_req_ids: list[str],
    rtm_requirements: dict[str, str],
) -> list[str]:
    """Deduplicate story ID aliases (e.g. RTM Req No + Jira Key + PRD US ID in the same story)."""
    canonical: str | None = None
    canonical_title = ""

    if tc_req_id and tc_req_id in rtm_requirements:
        canonical = tc_req_id
        canonical_title = rtm_requirements[tc_req_id]
    elif active_req_id:
        for rtm_id, rtm_title in rtm_requirements.items():
            if rtm_id.lower() == active_req_id.lower() or _token_in_text(active_req_id, rtm_title):
                canonical = rtm_id
                canonical_title = rtm_title
                break

    ordered: list[str] = []
    if canonical:
        ordered.append(canonical)
        for cand in [active_req_id, tc_req_id, *ref_req_ids]:
            if not cand or cand.lower() == canonical.lower():
                continue
            if _token_in_text(cand, canonical_title):
                continue
            ordered.append(cand)
        return _dedupe_str_list(ordered)

    # No matching RTM entry: prefer active section divider if its title already names a ref ID.
    if active_req_id:
        ordered.append(active_req_id)
        for cand in [tc_req_id, *ref_req_ids]:
            if not cand or cand.lower() == active_req_id.lower():
                continue
            if active_div_title and _token_in_text(cand, active_div_title):
                continue
            ordered.append(cand)
        return _dedupe_str_list(ordered)

    # Fallback: reference IDs + TC ID prefix.
    candidates = [*ref_req_ids]
    if tc_req_id:
        candidates.append(tc_req_id)
    return _dedupe_str_list(candidates)


def _normalize_approved(raw_status: str) -> bool:
    norm = _normalize_header(raw_status)
    if not norm:
        return True
    if norm in _UNAPPROVED_EXACT_STATUSES:
        return False
    if any(phrase in norm for phrase in _UNAPPROVED_PHRASES):
        return False
    return not norm.startswith(("drop ", "skip "))


def _extract_req_ids_from_reference(raw: str) -> list[str]:
    text = raw.strip()
    if not text:
        return []

    m_paren = _PAREN_REF_RE.match(text)
    if m_paren:
        source_text = m_paren.group(1)
    else:
        source_text = text

    results: list[str] = []
    seen_lower: set[str] = set()

    def _add(candidate: str) -> None:
        cleaned = candidate.strip()
        if not cleaned or len(cleaned) > 64:
            return
        low = cleaned.lower()
        if low in {"-", "n/a", "na", "none", "null", "gen-01"}:
            return
        if low not in seen_lower:
            seen_lower.add(low)
            results.append(cleaned)

    for part in re.split(r"[,;\n|]+", source_text):
        tok = part.strip()
        if not tok:
            continue
        if " " in tok:
            explicit = _EXPLICIT_REQ_ID_RE.findall(tok)
            if explicit:
                for item in explicit:
                    _add(item.upper())
            continue
        if not m_paren and _TC_PREFIX_ONLY_RE.match(tok):
            continue
        _add(tok)
    return results


def _extract_req_id_from_tc_id(tc_id: str) -> str | None:
    cleaned = tc_id.strip()
    m = _TC_TRAILING_SEQ_RE.search(cleaned)
    if not m:
        return None
    base = cleaned[: m.start()].strip()
    if not base or base.upper() == "GEN-01" or base.upper().startswith("GEN-"):
        return None
    if _REQ_BASE_RE.match(base):
        return base.upper()
    m_jira = _JIRA_KEY_RE.match(base)
    if m_jira and m_jira.group(1) not in {"TC", "HP", "NEG", "EDGE", "GEN"}:
        return base
    return None


def _strip_duplicate_precondition(steps: str, preconditions: str) -> str:
    if not steps or not preconditions:
        return steps
    lines = steps.splitlines()
    if not lines:
        return steps
    m = _PRECONDITION_LINE_RE.match(lines[0].strip())
    if not m:
        return steps
    inline_pre = _normalize_ws(m.group(1))
    norm_pre = _normalize_ws(preconditions)
    if not inline_pre or (
        inline_pre != norm_pre
        and inline_pre not in norm_pre
        and norm_pre not in inline_pre
    ):
        return steps
    remaining = [ln for ln in lines[1:] if ln.strip()]
    if not remaining:
        return ""
    if len(remaining) == 1:
        return _STEP_TWO_PREFIX_RE.sub("", remaining[0].strip()).strip()
    return "\n".join(remaining).strip()


def _dedupe_str_list(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        cleaned = item.strip()
        if not cleaned or cleaned.upper() == "GEN-01":
            continue
        low = cleaned.lower()
        if low not in seen:
            seen.add(low)
            out.append(cleaned)
    return out


def _has_password_literal(values: list[str]) -> bool:
    for val in values:
        if val and _PASSWORD_LITERAL_RE.search(val):
            return True
    return False


def _strip_quotes(text: str) -> str:
    val = text.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
        return val[1:-1]
    return val


def _normalize_execution_mode(raw: str) -> ExecutionMode | None:
    norm = _normalize_header(raw)
    if not norm:
        return None
    if norm in {"db only", "db", "database only", "sql only", "sql"}:
        return "db_only"
    if norm in {"api only", "api", "rest", "rest only", "api test", "endpoint", "backend api"}:
        return "api_only"
    if norm in {"ui db", "ui and db", "ui plus db", "hybrid", "ui database"}:
        return "ui_db"
    if norm in {"ui", "ui only", "browser", "browser only"}:
        return "ui"
    return None


def _parse_db_expected(raw: str) -> dict[str, Any]:
    """Parse concise spreadsheet DB expected shorthand into DbCheckSpec assertion fields."""
    text = raw.strip()
    if not text:
        return {"assertion_type": "row_count", "operator": ">=", "expected": "1", "column": None}

    if _DB_NO_ROWS_RE.match(text):
        return {"assertion_type": "no_rows", "operator": "==", "expected": "0", "column": None}

    m_cnt = _DB_ROW_COUNT_RE.match(text)
    if m_cnt:
        op = "==" if m_cnt.group(1) == "=" else m_cnt.group(1)
        num = m_cnt.group(2)
        if op == "==" and num == "0":
            return {"assertion_type": "no_rows", "operator": "==", "expected": "0", "column": None}
        return {"assertion_type": "row_count", "operator": op, "expected": num, "column": None}

    m_nn = _DB_NOT_NULL_RE.match(text)
    if m_nn:
        return {
            "assertion_type": "not_null",
            "column": m_nn.group(1),
            "operator": "==",
            "expected": None,
        }

    m_cont = _DB_CONTAINS_RE.match(text)
    if m_cont:
        return {
            "assertion_type": "field_contains",
            "column": m_cont.group(1),
            "operator": "==",
            "expected": _strip_quotes(m_cont.group(2)),
        }

    m_eq = _DB_EQUALS_RE.match(text)
    if m_eq:
        return {
            "assertion_type": "field_equals",
            "column": m_eq.group(1),
            "operator": "==",
            "expected": _strip_quotes(m_eq.group(2)),
        }

    if text.isdigit():
        if text == "0":
            return {"assertion_type": "no_rows", "operator": "==", "expected": "0", "column": None}
        return {"assertion_type": "row_count", "operator": "==", "expected": text, "column": None}

    return {"assertion_type": "row_count", "operator": ">=", "expected": "1", "column": None}


_VALID_API_METHODS: dict[str, ApiMethodFilter] = {
    "ANY": "ANY",
    "GET": "GET",
    "POST": "POST",
    "PUT": "PUT",
    "PATCH": "PATCH",
    "DELETE": "DELETE",
}


def _parse_single_api_check(raw_part: str, *, check_id: str) -> ApiCheckSpec | None:
    """Parse one concise API assertion shorthand string into an ApiCheckSpec."""
    text = raw_part.strip()
    if not text:
        return None

    method: ApiMethodFilter = "ANY"
    rest = text
    m_method = _API_METHOD_RE.match(text)
    if m_method:
        method = _VALID_API_METHODS[m_method.group(1).upper()]
        rest = m_method.group(2).strip()

    tokens = rest.split(None, 1)
    if not tokens:
        return None
    path_pattern = tokens[0].strip()
    tail = tokens[1].strip() if len(tokens) > 1 else ""

    if (
        not path_pattern
        or len(path_pattern) > 300
        or ("/" not in path_pattern and "*" not in path_pattern and "?" not in path_pattern)
    ):
        return None

    if tail.startswith("->"):
        tail = tail[2:].strip()

    expected_status: int | None = None
    m_status = _API_STATUS_RE.match(tail)
    if m_status:
        status_val = int(m_status.group(1))
        if not (100 <= status_val <= 599):
            return None
        expected_status = status_val
        tail = (m_status.group(2) or "").strip()
    elif _API_BAD_INT_STATUS_RE.match(tail):
        return None

    json_path: str | None = None
    operator: ApiJsonOperator = "equals"
    expected_value: str | None = None

    if tail:
        m_nn = _API_NOT_NULL_RE.match(tail)
        m_nx = _API_NOT_EXISTS_RE.match(tail)
        m_ex = _API_EXISTS_RE.match(tail)
        m_ct = _API_CONTAINS_RE.match(tail)
        m_eq_kw = _API_EQUALS_KW_RE.match(tail)
        m_eq_op = _API_EQUALS_OP_RE.match(tail)
        if m_nn:
            json_path = m_nn.group(1).strip()
            operator = "not_null"
        elif m_nx:
            json_path = m_nx.group(1).strip()
            operator = "not_exists"
        elif m_ex:
            json_path = m_ex.group(1).strip()
            operator = "exists"
        elif m_ct:
            json_path = m_ct.group(1).strip()
            operator = "contains"
            expected_value = _strip_quotes(m_ct.group(2))
            if not expected_value:
                return None
        elif m_eq_kw:
            json_path = m_eq_kw.group(1).strip()
            operator = "equals"
            expected_value = _strip_quotes(m_eq_kw.group(2))
            if not expected_value:
                return None
        elif m_eq_op:
            json_path = m_eq_op.group(1).strip()
            operator = "equals"
            expected_value = _strip_quotes(m_eq_op.group(2))
            if not expected_value:
                return None
        else:
            return None

        if not json_path or len(json_path) > 200:
            return None

    label_parts = [f"{method} {path_pattern}"]
    if expected_status is not None:
        label_parts.append(f"({expected_status})")
    if json_path:
        label_parts.append(f"· {json_path}")
    label = " ".join(label_parts)[:200]

    return ApiCheckSpec(
        id=check_id,
        label=label,
        method=method,
        path_pattern=path_pattern,
        expected_status=expected_status,
        json_path=json_path,
        operator=operator,
        expected_value=expected_value,
    )


def _parse_api_request_cell(raw: str) -> tuple[dict[str, Any], str | None]:
    """Parse the optional API request cell: JSON {"headers", "query_params", "json_body"} for api_only."""
    text = (raw or "").strip()
    if not text:
        return {}, None
    try:
        data = json.loads(text)
    except ValueError:
        return {}, 'API request must be JSON like {"headers": {...}, "json_body": {...}}.'
    if not isinstance(data, dict) or set(data) - {"headers", "query_params", "json_body"}:
        return {}, "API request keys must be headers, query_params and/or json_body."
    out: dict[str, Any] = {}
    for key in ("headers", "query_params"):
        if key in data:
            if not isinstance(data[key], dict):
                return {}, f"API request '{key}' must be an object."
            out[key] = {str(k): str(v) for k, v in data[key].items()}
    if "json_body" in data:
        out["json_body"] = data["json_body"]
    return out, None


def _parse_api_checks_cell(
    raw: str,
    *,
    case_id: str,
    row_number: int,
) -> tuple[list[ApiCheckSpec], list[str]]:
    """Parse semicolon- or newline-separated API assertion shorthand into ApiCheckSpec items."""
    text = raw.strip()
    if not text:
        return [], []
    slug_id = re.sub(r"[^a-z0-9]+", "_", case_id.lower()).strip("_") or "row"
    checks: list[ApiCheckSpec] = []
    parse_warnings: list[str] = []
    parts = [p.strip() for p in re.split(r"[;\n]+", text) if p.strip()]
    for idx, part in enumerate(parts, start=1):
        parsed = _parse_single_api_check(part, check_id=f"apic_{slug_id}_{idx}")
        if parsed is None:
            parse_warnings.append(
                f"Row {row_number} ({case_id}): could not parse API check '{part[:120]}' — skipped."
            )
        else:
            checks.append(parsed)
    return checks, parse_warnings


def parse_spreadsheet(
    raw_bytes: bytes,
    *,
    filename: str,
    default_persona: str = "standard_user",
    sheet_name: str | None = None,
    column_mapping: dict[str, str | None] | None = None,
    source_type: Literal["excel", "csv", "google_drive"] | None = None,
    source_url: str | None = None,
    auth_mode: Literal["oauth", "service_account", "public_link"] | None = None,
) -> ImportPreviewResult:
    """Parse an .xlsx, .xlsm, or .csv spreadsheet into a normalized BugHive import preview."""
    if not raw_bytes:
        raise SheetImportError(400, "Uploaded spreadsheet file is empty.")
    if len(raw_bytes) > MAX_FILE_BYTES:
        max_mb = MAX_FILE_BYTES // (1024 * 1024)
        raise SheetImportError(400, f"Spreadsheet exceeds the maximum allowed size of {max_mb} MB.")
    if raw_bytes[:8].startswith(b"\xd0\xcf\x11\xe0"):
        raise SheetImportError(
            400,
            "Legacy .xls files are not supported. Please save as .xlsx or .csv and re-upload.",
        )

    safe_name = Path((filename or "spreadsheet").replace("\\", "/")).name or "spreadsheet"
    ext = Path(safe_name).suffix.lower()
    is_zip = raw_bytes[:2] == b"PK"

    if not is_zip and ext == ".xls":
        raise SheetImportError(
            400,
            "Legacy .xls files are not supported. Please save as .xlsx or .csv and re-upload.",
        )

    is_excel = is_zip or ext in {".xlsx", ".xlsm"}
    if not is_excel:
        if raw_bytes[:5] == b"%PDF-":
            raise SheetImportError(
                400,
                "PDF files are not supported here. Upload an .xlsx, .xlsm, or .csv spreadsheet.",
            )
        if b"\x00" in raw_bytes[:1024]:
            raise SheetImportError(
                400,
                "Unsupported binary file format. Please upload an .xlsx, .xlsm, or .csv file.",
            )

    resolved_source_type: Literal["excel", "csv", "google_drive"] = (
        source_type if source_type is not None else ("excel" if is_excel else "csv")
    )
    resolved_persona = default_persona.strip() or "standard_user"

    warnings: list[str] = []
    rtm_requirements: dict[str, str] = {}
    horizontal_merge_rows: set[int] = set()
    merged_continuation_cells: set[tuple[int, int]] = set()
    rows_truncated = False

    if is_excel:
        try:
            wb = load_workbook(io.BytesIO(raw_bytes), data_only=True)
        except Exception as exc:
            raise SheetImportError(400, f"Could not read Excel workbook: {exc}") from exc
        try:
            available_sheets = list(wb.sheetnames)
            selected_sheet = _select_excel_sheet(wb, sheet_name)
            rtm_requirements = _scan_rtm_sheet(wb)
            ws = wb[selected_sheet]
            grid, horizontal_merge_rows, merged_continuation_cells, rows_truncated = (
                _extract_sheet_grid(ws, max_rows=MAX_SCANNED_ROWS)
            )
        finally:
            wb.close()
    else:
        available_sheets = ["CSV"]
        if sheet_name is not None and sheet_name.strip().lower() != "csv":
            raise SheetImportError(
                400,
                f"Sheet '{sheet_name}' not found. Available sheets: CSV.",
            )
        selected_sheet = "CSV"
        grid, rows_truncated = _load_csv_rows(raw_bytes)

    if rows_truncated:
        warnings.append(
            f"Spreadsheet exceeded the {MAX_SCANNED_ROWS}-row scan limit; "
            f"only the first {MAX_SCANNED_ROWS} rows were inspected."
        )

    if not grid:
        warnings.append(f"Selected sheet '{selected_sheet}' is empty.")
        return ImportPreviewResult(
            source_type=resolved_source_type,
            source_name=safe_name,
            source_url=source_url,
            auth_mode=auth_mode,
            available_sheets=available_sheets,
            selected_sheet=selected_sheet,
            header_row=1,
            detected_headers=[],
            column_mapping={f: None for f in _CORE_IMPORT_FIELDS},
            test_cases=[],
            requirements=[],
            warnings=warnings,
            stats=ImportStats(
                total_rows=0,
                valid_count=0,
                invalid_count=0,
                approved_count=0,
                skipped_count=0,
            ),
        )

    header_row, detected_headers, auto_mapping, confident_headers = _detect_header_row(
        grid, horizontal_merge_rows
    )
    if not confident_headers:
        warnings.append(
            f"Could not confidently detect column headers; defaulted to row {header_row}. "
            "Review column mapping before importing."
        )

    effective_mapping, dim_overridden = _apply_column_mapping_override(
        auto_mapping, column_mapping, detected_headers, warnings
    )
    header_to_idx = {h: idx for idx, h in enumerate(detected_headers)}
    col_idx: dict[str, int | None] = {
        field: header_to_idx.get(header) if header is not None else None
        for field, header in effective_mapping.items()
    }

    # Detect secondary Pos/Neg hint column (e.g. BugHive export has both Type and Pos/Neg).
    pos_neg_col: int | None = None
    if effective_mapping["dimension"] is not None or not dim_overridden:
        dim_col_index = col_idx["dimension"]
        for idx, h in enumerate(detected_headers):
            if idx != dim_col_index and _normalize_header(h) in _POS_NEG_HEADERS:
                pos_neg_col = idx
                break

    # Collect raw assembled test case records so multi-row continuations merge before validation.
    raw_cases: list[dict[str, Any]] = []
    req_titles: dict[str, str] = dict(rtm_requirements)
    active_req_id: str | None = None
    active_div_title: str = ""
    cases_truncated = False
    password_detected = False
    can_continue = col_idx["test_id"] is not None or col_idx["title"] is not None
    allow_continuation = False

    def _get_val(row: list[str], idx: int | None) -> str:
        if idx is None or idx >= len(row):
            return ""
        return row[idx].strip()

    def _get_own_val(row: list[str], row_num: int, idx: int | None) -> str:
        if idx is None or idx >= len(row):
            return ""
        if (row_num, idx + 1) in merged_continuation_cells:
            return ""
        return row[idx].strip()

    for r_idx in range(header_row, len(grid)):
        row_num = r_idx + 1
        row = grid[r_idx]

        # Skip completely empty rows or rows whose only values are propagated vertical merges.
        if not any(cell.strip() for cell in row):
            continue
        has_own_cell = any(
            cell.strip() and (row_num, c_idx + 1) not in merged_continuation_cells
            for c_idx, cell in enumerate(row)
        )
        if not has_own_cell:
            continue

        is_divider, div_req_id, div_title = _parse_section_divider(
            row,
            row_num,
            horizontal_merge_rows,
            col_idx["navigation_goal"],
            col_idx["expected_observable_assertion"],
        )
        if is_divider:
            active_req_id = div_req_id
            active_div_title = div_title or ""
            allow_continuation = False
            if div_req_id:
                aliased_in_rtm = any(
                    rtm_id.lower() == div_req_id.lower() or _token_in_text(div_req_id, rtm_title)
                    for rtm_id, rtm_title in rtm_requirements.items()
                )
                if not aliased_in_rtm:
                    req_titles.setdefault(div_req_id, div_title or div_req_id)
            continue

        own_tc_id = _get_own_val(row, row_num, col_idx["test_id"])
        own_title = _get_own_val(row, row_num, col_idx["title"])
        own_steps = _get_own_val(row, row_num, col_idx["navigation_goal"])
        own_expected = _get_own_val(row, row_num, col_idx["expected_observable_assertion"])
        own_db_query = _get_own_val(row, row_num, col_idx["db_query"])
        own_api_check = _get_own_val(row, row_num, col_idx["api_check"])

        # Multi-row continuation: empty own test_id & empty own title with step/expected text.
        if (
            can_continue
            and allow_continuation
            and raw_cases
            and not own_tc_id
            and not own_title
            and not own_db_query
            and (own_steps or own_expected or own_api_check)
        ):
            prev = raw_cases[-1]
            if own_steps:
                prev["navigation_goal"] = (
                    f"{prev['navigation_goal']}\n{own_steps}"
                    if prev["navigation_goal"]
                    else own_steps
                )
            if own_expected:
                prev["expected_observable_assertion"] = (
                    f"{prev['expected_observable_assertion']}\n{own_expected}"
                    if prev["expected_observable_assertion"]
                    else own_expected
                )
            if own_api_check:
                prev["api_check"] = (
                    f"{prev['api_check']}\n{own_api_check}"
                    if prev["api_check"]
                    else own_api_check
                )
            if not password_detected and _has_password_literal(
                [own_steps, own_expected, own_api_check]
            ):
                password_detected = True
            continue

        tc_id_raw = _get_val(row, col_idx["test_id"])
        title_raw = _get_val(row, col_idx["title"])
        steps_raw = _get_val(row, col_idx["navigation_goal"])
        expected_raw = _get_val(row, col_idx["expected_observable_assertion"])
        exec_mode_raw = _get_val(row, col_idx["execution_mode"])
        db_query_raw = _get_val(row, col_idx["db_query"])
        db_expected_raw = _get_val(row, col_idx["db_expected"])
        api_check_raw = _get_val(row, col_idx["api_check"])
        api_request_raw = _get_val(row, col_idx["api_request"])

        # Skip stray footer/annotation rows that lack core test-case fields and DB query.
        if not any((tc_id_raw, title_raw, steps_raw, expected_raw, db_query_raw)):
            continue

        if len(raw_cases) >= MAX_PARSED_CASES:
            cases_truncated = True
            break

        precond_raw = _get_val(row, col_idx["preconditions"])
        severity_raw = _get_val(row, col_idx["severity"])
        dim_raw = _get_val(row, col_idx["dimension"])
        pos_neg_raw = _get_val(row, pos_neg_col)
        persona_raw = _get_val(row, col_idx["persona"])
        ref_raw = _get_val(row, col_idx["source_req_ids"])
        status_raw = _get_val(row, col_idx["status"])
        note_raw = _get_val(row, col_idx["review_note"])

        steps_clean = _strip_duplicate_precondition(steps_raw, precond_raw)

        ref_req_ids = _extract_req_ids_from_reference(ref_raw)
        tc_req_id = _extract_req_id_from_tc_id(tc_id_raw)
        req_ids = _resolve_canonical_story_ids(
            tc_req_id=tc_req_id,
            active_req_id=active_req_id,
            active_div_title=active_div_title,
            ref_req_ids=ref_req_ids,
            rtm_requirements=rtm_requirements,
        )

        if not password_detected and _has_password_literal(
            [title_raw, precond_raw, steps_raw, expected_raw, note_raw, persona_raw, api_check_raw]
        ):
            password_detected = True

        allow_continuation = bool(own_tc_id or own_title or own_db_query)
        raw_cases.append(
            {
                "row_number": row_num,
                "raw_test_id": tc_id_raw,
                "title": title_raw,
                "preconditions": precond_raw,
                "navigation_goal": steps_clean,
                "expected_observable_assertion": expected_raw,
                "severity": _normalize_severity(severity_raw),
                "dimension": (
                    "imported"
                    if dim_overridden and effective_mapping["dimension"] is None
                    else _normalize_dimension(dim_raw, pos_neg_raw)
                ),
                "category": (
                    ""
                    if dim_overridden and effective_mapping["dimension"] is None
                    else _normalize_category(dim_raw)
                ),
                "persona": persona_raw or resolved_persona,
                "source_req_ids": req_ids,
                "approved": _normalize_approved(status_raw),
                "imported_status": _normalize_imported_status(status_raw),
                "review_note": note_raw,
                "execution_mode_raw": exec_mode_raw,
                "db_query": db_query_raw,
                "db_expected": db_expected_raw,
                "api_check": api_check_raw,
                "api_request": api_request_raw,
            }
        )

    if cases_truncated:
        warnings.append(
            f"Parsed test cases capped at {MAX_PARSED_CASES}; remaining rows were omitted."
        )

    # Finalize test IDs, fallback titles, deterministic validation, and requirements list.
    preview_cases: list[ImportPreviewCase] = []
    seen_test_ids: set[str] = set()
    auto_seq = 1
    derived_title_count = 0

    for item in raw_cases:
        raw_id = re.sub(r"\s+", " ", item["raw_test_id"]).strip()
        if not raw_id:
            while f"tc-imp-{auto_seq:02d}" in seen_test_ids:
                auto_seq += 1
            final_id = f"TC-IMP-{auto_seq:02d}"
            auto_seq += 1
        elif raw_id.lower() in seen_test_ids:
            suffix = 2
            while f"{raw_id}-{suffix}".lower() in seen_test_ids:
                suffix += 1
            final_id = f"{raw_id}-{suffix}"
        else:
            final_id = raw_id
        seen_test_ids.add(final_id.lower())

        title = item["title"].strip()
        goal = item["navigation_goal"].strip()
        expected = item["expected_observable_assertion"].strip()
        if not title and goal:
            first_line = next((ln.strip() for ln in goal.splitlines() if ln.strip()), "")
            title = first_line[:100].strip()
            derived_title_count += 1

        issues: list[str] = []
        if not title:
            issues.append("Title is required.")
        elif len(title) > 300:
            issues.append("Title exceeds 300 characters.")

        explicit_mode = _normalize_execution_mode(item["execution_mode_raw"])
        db_query = item["db_query"].strip()
        db_expected = item["db_expected"].strip()
        db_checks: list[DbCheckSpec] = []

        api_check_raw = item["api_check"].strip()
        is_api_only = explicit_mode == "api_only" or (
            explicit_mode is None and not db_query and api_check_raw and not goal and not expected
        )
        if is_api_only:
            exec_mode = "api_only"
            if db_query:
                warnings.append(f"Row {item['row_number']} ({final_id}): DB query ignored for api_only case.")
        elif db_query:
            if explicit_mode == "db_only" or (not goal and not expected):
                exec_mode: ExecutionMode = "db_only"
            else:
                exec_mode = "ui_db"
            try:
                cleaned_sql = validate_readonly_sql(db_query)
            except DbGuardrailError as exc:
                issues.append(f"Unsafe or invalid DB query: {exc}")
            else:
                if len(cleaned_sql) > 4000:
                    issues.append("DB query exceeds the maximum length of 4000 characters.")
                else:
                    parsed_exp = _parse_db_expected(db_expected)
                    slug_id = re.sub(r"[^a-z0-9]+", "_", final_id.lower()).strip("_") or "row"
                    check_label = f"DB check: {title or final_id}"[:200]
                    db_checks.append(
                        DbCheckSpec(
                            id=f"dbc_{slug_id}_1",
                            label=check_label,
                            query=cleaned_sql,
                            assertion_type=parsed_exp["assertion_type"],
                            column=parsed_exp["column"],
                            operator=parsed_exp["operator"],
                            expected=parsed_exp["expected"],
                        )
                    )
        elif explicit_mode == "db_only":
            exec_mode = "db_only"
            issues.append("DB query is required when execution_mode is 'db_only'.")
        elif explicit_mode == "ui_db":
            exec_mode = "ui_db"
            issues.append("DB query is required when execution_mode is 'ui_db'.")
        else:
            exec_mode = "ui"

        api_checks: list[ApiCheckSpec] = []
        if api_check_raw:
            if exec_mode == "db_only":
                warnings.append(
                    f"Row {item['row_number']} ({final_id}): API checks ignored for db_only case."
                )
            else:
                parsed_api, api_warns = _parse_api_checks_cell(
                    api_check_raw,
                    case_id=final_id,
                    row_number=item["row_number"],
                )
                api_checks = parsed_api
                warnings.extend(api_warns)

        if exec_mode == "api_only":
            request_fields, request_issue = _parse_api_request_cell(item["api_request"])
            if request_issue:
                issues.append(request_issue)
            api_checks = [c.model_copy(update=request_fields) for c in api_checks]
            if not api_checks:
                issues.append("API check is required when execution_mode is 'api_only'.")
            for chk in api_checks:
                if chk.method == "ANY" or "*" in chk.path_pattern:
                    issues.append(f"API check '{chk.path_pattern}' needs a method and a concrete path for api_only.")
        elif item["api_request"].strip():
            warnings.append(f"Row {item['row_number']} ({final_id}): API request ignored (only used by api_only).")

        if exec_mode not in {"db_only", "api_only"}:
            if len(goal) < 5:
                issues.append("Test steps / navigation goal must be at least 5 characters.")
            if len(expected) < 5:
                issues.append("Expected result must be at least 5 characters.")

        valid = len(issues) == 0
        approved = bool(item["approved"]) if valid else False

        for req_id in item["source_req_ids"]:
            req_titles.setdefault(req_id, req_id)

        preview_cases.append(
            ImportPreviewCase(
                row_number=item["row_number"],
                test_id=final_id,
                dimension=item["dimension"],
                category=item["category"],
                title=title,
                severity=item["severity"],
                persona=item["persona"],
                preconditions=item["preconditions"],
                navigation_goal=goal,
                expected_observable_assertion=expected,
                source_req_ids=item["source_req_ids"],
                approved=approved,
                imported_status=item["imported_status"],
                review_note=item["review_note"],
                execution_mode=exec_mode,
                db_checks=db_checks,
                api_checks=api_checks,
                valid=valid,
                issues=issues,
            )
        )

    if derived_title_count > 0:
        warnings.append(
            f"Derived title from test steps for {derived_title_count} row(s) with an empty title."
        )
    if password_detected:
        warnings.append(
            "Detected possible plaintext password literal(s) in imported cells. "
            "Remove raw passwords from test steps and use Execute's transient "
            "Test password field ([REDACTED]) instead."
        )
    if not preview_cases:
        warnings.append(f"No test case rows were found in sheet '{selected_sheet}'.")

    requirements = [
        RequirementSpec(
            req_id=req_id,
            title=title,
            source="pasted",
            version="imported-sheet",
            excerpt=title,
        )
        for req_id, title in req_titles.items()
    ]

    valid_count = sum(1 for c in preview_cases if c.valid)
    invalid_count = len(preview_cases) - valid_count
    approved_count = sum(1 for c in preview_cases if c.valid and c.approved)
    skipped_count = sum(1 for c in preview_cases if c.valid and not c.approved)

    public_mapping: dict[str, str | None] = {
        f: effective_mapping[f] for f in _CORE_IMPORT_FIELDS
    }
    for f in (*_DB_IMPORT_FIELDS, *_API_IMPORT_FIELDS):
        if effective_mapping[f] is not None or (
            column_mapping is not None and f in column_mapping
        ):
            public_mapping[f] = effective_mapping[f]

    return ImportPreviewResult(
        source_type=resolved_source_type,
        source_name=safe_name,
        source_url=source_url,
        auth_mode=auth_mode,
        available_sheets=available_sheets,
        selected_sheet=selected_sheet,
        header_row=header_row,
        detected_headers=detected_headers,
        column_mapping=public_mapping,
        test_cases=preview_cases,
        requirements=requirements,
        warnings=warnings,
        stats=ImportStats(
            total_rows=len(preview_cases),
            valid_count=valid_count,
            invalid_count=invalid_count,
            approved_count=approved_count,
            skipped_count=skipped_count,
        ),
    )


def build_import_template_xlsx() -> bytes:
    """Build a formatted .xlsx import template with 3 synthetic examples and Instructions."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Test Script"
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"

    thin = Side(style="thin", color="BDBDBD")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    font_base = Font(name="Arial", size=10, color="1F2937")
    font_bold = Font(name="Arial", size=10, bold=True, color="111827")
    font_banner = Font(name="Arial", size=14, bold=True, color="111827")
    align_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def _fill(hex_color: str) -> PatternFill:
        return PatternFill(start_color=hex_color, end_color=hex_color, fill_type="solid")

    for col_idx, header in enumerate(_TEMPLATE_HEADERS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.fill = _fill("A4C2F4")
        cell.font = font_bold
        cell.alignment = align_center
        cell.border = border
    ws.row_dimensions[1].height = 26

    sample_rows: tuple[tuple[str, ...], ...] = (
        (
            "TC-001",
            "Standard user signs in and views catalog",
            "Positive",
            "P1 - Critical",
            "happy_path",
            "standard_user",
            "User is on the login page with a valid test account.",
            "Enter the configured test username and [REDACTED] password, then click Login.",
            "Catalog page loads with product cards and shopping cart icon visible.",
            "Not Tested",
            "Core smoke scenario for login and catalog rendering.",
            "REQ-AUTH-01",
        ),
        (
            "TC-002",
            "Locked user cannot sign in",
            "Negative",
            "P2 - High",
            "negative_auth",
            "locked_out_user",
            "User is on the login page.",
            "Enter locked_out_user with the test credentials and submit the login form.",
            "An error banner explains the account is locked and access is denied.",
            "Not Tested",
            "Verify no navigation to catalog occurs.",
            "REQ-AUTH-01, REQ-SEC-01",
        ),
        (
            "TC-003",
            "Checkout blocks submission when postal code is blank",
            "Negative",
            "P3 - Medium",
            "edge_boundary",
            "standard_user",
            "User is signed in with one item in the shopping cart.",
            (
                "Open cart, start checkout, fill first and last name, leave postal code empty, "
                "and click Continue."
            ),
            "Inline validation error requests a postal code and blocks progression.",
            "Not Tested",
            "Boundary check for required checkout form field.",
            "REQ-CHECKOUT-01",
        ),
    )

    prio_fills = {"P1 - Critical": "EA9999", "P2 - High": "F8CA9C", "P3 - Medium": "FFE499"}
    for row_idx, values in enumerate(sample_rows, start=2):
        for col_idx, val in enumerate(values, start=1):
            c = ws.cell(row=row_idx, column=col_idx, value=val)
            c.font = font_base
            c.border = border
            c.alignment = align_center if col_idx in {1, 3, 4, 5, 6, 10} else align_left
        prio_hex = prio_fills.get(values[3])
        if prio_hex:
            ws.cell(row=row_idx, column=4).fill = _fill(prio_hex)
        ws.cell(row=row_idx, column=10).fill = _fill("EFEFEF")
        ws.row_dimensions[row_idx].height = 38

    ws.auto_filter.ref = f"A1:L{1 + len(sample_rows)}"

    dv_status = DataValidation(
        type="list",
        formula1='"Not Tested,Passed,Failed,Drop"',
        allow_blank=True,
    )
    dv_prio = DataValidation(
        type="list",
        formula1='"P1 - Critical,P2 - High,P3 - Medium,P4 - Low"',
        allow_blank=True,
    )
    dv_type = DataValidation(
        type="list",
        formula1='"happy_path,negative_auth,edge_boundary,manual"',
        allow_blank=True,
    )
    ws.add_data_validation(dv_status)
    ws.add_data_validation(dv_prio)
    ws.add_data_validation(dv_type)
    dv_status.add("J2:J201")
    dv_prio.add("D2:D201")
    dv_type.add("E2:E201")

    widths = {
        1: 14,
        2: 34,
        3: 11,
        4: 15,
        5: 16,
        6: 18,
        7: 28,
        8: 40,
        9: 36,
        10: 13,
        11: 30,
        12: 24,
    }
    for col_idx, width in widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    ws_info = wb.create_sheet("Instructions")
    ws_info.views.sheetView[0].showGridLines = True
    ws_info.merge_cells("A1:C1")
    ws_info["A1"] = "BugHive Test Case Import Template — Instructions"
    for col_idx in range(1, 4):
        c = ws_info.cell(row=1, column=col_idx)
        c.fill = _fill("C9DAF8")
        c.font = font_banner
        c.alignment = align_left
        c.border = border
    ws_info.row_dimensions[1].height = 28

    for col_idx, h in enumerate(("Column", "Required", "Accepted Values & Tips"), start=1):
        c = ws_info.cell(row=3, column=col_idx, value=h)
        c.fill = _fill("A4C2F4")
        c.font = font_bold
        c.alignment = align_center
        c.border = border
    ws_info.row_dimensions[3].height = 24

    guide_rows = (
        ("TC ID", "Optional", "Unique test identifier (e.g. TC-001). Auto-generated if blank."),
        ("Title / Description", "Required", "Short scenario title (1–300 characters)."),
        ("Pos/Neg & Type", "Optional", "happy_path, negative_auth, edge_boundary, or manual."),
        ("Priority", "Optional", "P1/Critical, P2/High, P3/Medium, or P4/Low (defaults to High)."),
        (
            "Persona",
            "Optional",
            "User role/account name; defaults to the run's configured persona.",
        ),
        ("Precondition", "Optional", "Initial state or setup needed before executing test steps."),
        (
            "Test Steps",
            "Required",
            (
                "Actionable steps or goal (>= 5 chars). Never store plaintext passwords; "
                "use [REDACTED] and pass credentials via Execute's transient Test password field."
            ),
        ),
        (
            "Expected Result",
            "Required",
            "Observable UI or behavior assertion (>= 5 chars) verified by the Browser Agent.",
        ),
        ("Status", "Optional", "Drop / Skip / Out of Scope marks the case unapproved (skipped)."),
        ("Notes", "Optional", "Review notes or execution hints."),
        (
            "Reference",
            "Optional",
            "Comma-separated requirement IDs (e.g. REQ-AUTH-01, REQ-SEC-01).",
        ),
    )
    for row_idx, (col_name, req_flag, tip) in enumerate(guide_rows, start=4):
        for col_idx, val in enumerate((col_name, req_flag, tip), start=1):
            c = ws_info.cell(row=row_idx, column=col_idx, value=val)
            c.font = font_bold if col_idx == 1 else font_base
            c.alignment = align_center if col_idx == 2 else align_left
            c.border = border
        ws_info.row_dimensions[row_idx].height = 26

    ws_info.column_dimensions["A"].width = 22
    ws_info.column_dimensions["B"].width = 12
    ws_info.column_dimensions["C"].width = 74

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
