"""Excel (.xlsx) and CSV export generators for the 4-sheet SIT Test Script workbook."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.chart import PieChart, Reference
from openpyxl.chart.series import DataPoint
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.worksheet import Worksheet

from app.signoff.generator import compute_signoff_facts

PRIORITY_LEVELS: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "critical",
        "P1 - Critical",
        "EA9999",
        "F4CCCC",
        "Blocker or core authentication, security, or data-integrity flow; release cannot proceed if failing.",
    ),
    (
        "high",
        "P2 - High",
        "F8CA9C",
        "FBE4CD",
        "Major functional flow or primary user journey with high business impact.",
    ),
    (
        "medium",
        "P3 - Medium",
        "FFE499",
        "FFF1CC",
        "Secondary feature, edge case, or validation behavior with an acceptable workaround.",
    ),
    (
        "low",
        "P4 - Low",
        "B6D6A8",
        "D9EAD2",
        "Minor UI, informational, or low-frequency scenario.",
    ),
)

_PRIORITY_BY_SEVERITY: dict[str, tuple[str, str, str]] = {
    sev: (label, header_hex, light_hex) for sev, label, header_hex, light_hex, _ in PRIORITY_LEVELS
}
_SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}

_POS_NEG_MAP = {
    "happy_path": "Positive",
    "edge_boundary": "Negative",
    "negative_auth": "Negative",
    "manual": "Custom",
}

_TEST_SCRIPT_HEADERS: tuple[str, ...] = (
    "TC ID",
    "Title / Description",
    "Pos/Neg",
    "Priority",
    "Type",
    "Precondition",
    "Test Steps",
    "Expected Result",
    "Status",
    "Tested By",
    "Execution Date",
    "Notes",
    "Reference",
    "Feature Priority",
)

_DEFECT_HEADERS: tuple[str, ...] = (
    "No",
    "Description",
    "Defect ticket Number",
    "Raised Date",
    "Resolved Date",
    "TTR (Time to Resolve) in Hours",
    "Status",
    "Note SIT",
)

_THIN_SIDE = Side(style="thin", color="BDBDBD")
_BORDER_THIN = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_THIN_SIDE)

_FONT_FAMILY = "Arial"
_FONT_BASE = Font(name=_FONT_FAMILY, size=10, color="1F2937")
_FONT_BOLD = Font(name=_FONT_FAMILY, size=10, bold=True, color="111827")
_FONT_BANNER = Font(name=_FONT_FAMILY, size=15, bold=True, color="111827")
_FONT_LINK = Font(name=_FONT_FAMILY, size=10, color="1155CC", underline="single")

_ALIGN_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
_ALIGN_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _formula(ws: Worksheet, row: int, column: int, text: str) -> Any:
    """Write a formula this module built. Every other "=..." string is exported as text."""
    cell = ws.cell(row=row, column=column, value=text)
    ws.__dict__.setdefault("_bughive_formulas", set()).add(cell.coordinate)
    return cell


def _neutralize_formulas(wb: Workbook) -> None:
    """Turn data that starts with "=" (titles, notes, page text) into plain text cells.

    openpyxl stores any string starting with "=" as a live formula, so an uploaded
    requirement or a tested page could plant one (for example =HYPERLINK or =WEBSERVICE).
    """
    for ws in wb.worksheets:
        trusted = ws.__dict__.get("_bughive_formulas", set())
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type == "f" and cell.coordinate not in trusted:
                    cell.data_type = "s"


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: Any) -> Any:
    """Prefix a quote so spreadsheet apps show the value as text instead of running it."""
    if isinstance(value, str) and value.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + value
    return value


def _fill(hex_color: str) -> PatternFill:
    return PatternFill(start_color=hex_color, end_color=hex_color, fill_type="solid")


def priority_info(severity: str) -> tuple[str, str, str]:
    """Map severity string to (label, strong_hex, light_hex)."""
    return _PRIORITY_BY_SEVERITY.get(severity.lower(), _PRIORITY_BY_SEVERITY["medium"])


def _format_date(iso_str: str | None) -> str:
    if not iso_str:
        return ""
    raw = str(iso_str).strip()
    try:
        return datetime.fromisoformat(raw).strftime("%Y-%m-%d")
    except ValueError:
        return raw[:10] if len(raw) >= 10 else raw


def _latest_executions_by_case(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    final_outcomes = {"test_passed", "bug_detected", "agent_blocked"}
    latest: dict[str, dict[str, Any]] = {}
    for ex in run.get("executions", []):
        if ex.get("outcome") in final_outcomes:
            latest[str(ex.get("test_case_id", ""))] = ex
    return latest


def _format_steps(tc: dict[str, Any]) -> str:
    pre = str(tc.get("preconditions") or "").strip()
    goal = str(tc.get("navigation_goal") or "").strip()
    if pre and goal:
        return f"1. Precondition: {pre}\n2. {goal}"
    if goal:
        return f"1. {goal}"
    if pre:
        return f"1. {pre}"
    return ""


def _format_api_check_notes(api_results: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for chk in api_results:
        tag = "API PASS" if chk.get("passed") else "API FAIL"
        label = str(chk.get("label") or chk.get("check_id") or "check").strip()
        err = str(chk.get("error") or "").strip()
        if err:
            parts.append(f"[{tag}] {label}: {err}")
        elif chk.get("passed"):
            actual = str(chk.get("actual_summary") or "").strip()
            parts.append(f"[{tag}] {label}: {actual}" if actual else f"[{tag}] {label}")
        else:
            exp = str(chk.get("expected_summary") or "").strip()
            act = str(chk.get("actual_summary") or "").strip()
            parts.append(f"[{tag}] {label}: expected {exp}, actual {act}")
    return " | ".join(parts)


def _format_api_error_notes(api_logs: list[dict[str, Any]], max_items: int = 5) -> str:
    parts: list[str] = []
    for log in api_logs:
        if not isinstance(log, dict):
            continue
        try:
            status = int(log.get("status", 200))
        except (TypeError, ValueError):
            status = 200
        if log.get("ok", True) and status < 400:
            continue
        method = str(log.get("method") or "GET").upper()
        path = str(log.get("path") or "/")
        excerpt = " ".join(str(log.get("response_excerpt") or "").split())
        if len(excerpt) > 120:
            excerpt = f"{excerpt[:117]}..."
        line = f"[API {status}] {method} {path}"
        if excerpt:
            line = f"{line}: {excerpt}"
        parts.append(line)
        if len(parts) >= max_items:
            break
    return " | ".join(parts)


def _format_db_check_notes(db_results: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for chk in db_results:
        tag = "DB PASS" if chk.get("passed") else "DB FAIL"
        label = str(chk.get("label") or chk.get("check_id") or "check").strip()
        err = str(chk.get("error") or "").strip()
        if err:
            parts.append(f"[{tag}] {label}: {err}")
        elif chk.get("passed"):
            actual = str(chk.get("actual_summary") or "").strip()
            parts.append(f"[{tag}] {label}: {actual}" if actual else f"[{tag}] {label}")
        else:
            exp = str(chk.get("expected_summary") or "").strip()
            act = str(chk.get("actual_summary") or "").strip()
            parts.append(f"[{tag}] {label}: expected {exp}, actual {act}")
    return " | ".join(parts)


def _case_status_and_notes(
    tc: dict[str, Any],
    ex: dict[str, Any] | None,
) -> tuple[str, str]:
    if not tc.get("approved", True):
        return "Drop", str(tc.get("review_note") or "").strip()
    if ex is None:
        return "Not Tested", str(tc.get("review_note") or "").strip()

    outcome = ex.get("outcome")
    evidence = str(ex.get("evidence_summary") or "").strip()
    review_note = str(tc.get("review_note") or "").strip()
    deviations = [str(d).strip() for d in ex.get("deviation_notes", []) if str(d).strip()]
    dev_suffix = " | ".join(f"[Deviation] {d}" for d in deviations)
    api_check_suffix = _format_api_check_notes(list(ex.get("api_check_results") or []))
    api_err_suffix = _format_api_error_notes(list(ex.get("api_logs") or []))
    db_suffix = _format_db_check_notes(list(ex.get("db_check_results") or []))

    def _with_extras(base: str) -> str:
        parts = [
            p
            for p in (base, dev_suffix, api_check_suffix, api_err_suffix, db_suffix)
            if p
        ]
        return "\n".join(parts)

    if outcome == "test_passed":
        return "Passed", _with_extras(evidence or review_note)
    if outcome == "bug_detected":
        return "Failed", _with_extras(evidence or review_note)
    if outcome == "agent_blocked":
        reason = str(ex.get("failure_reason") or "unknown").strip()
        action_needed = str(ex.get("blocker_action_needed") or "").strip()
        blocked_note = f"BLOCKED ({reason}): {evidence}".strip()
        if action_needed:
            blocked_note = f"{blocked_note} | Action needed: {action_needed}"
        return "Not Tested", _with_extras(blocked_note)
    return "Not Tested", review_note


def group_test_cases_by_requirement(run: dict[str, Any]) -> list[dict[str, Any]]:
    """Group test cases by primary requirement preserving `run['requirements']` order.

    Unlinked cases are placed under `GEN-01`. Each case receives a deterministic exported
    TC ID (`{req_no}-{seq:02d}`) and keeps its original `test_id` + all `source_req_ids`
    for traceability.
    """
    latest_exec = _latest_executions_by_case(run)
    ordered_groups: dict[str, dict[str, Any]] = {}
    for req in run.get("requirements", []):
        req_no = str(req.get("req_id", "")).strip()
        if not req_no or req_no in ordered_groups:
            continue
        ordered_groups[req_no] = {
            "req_no": req_no,
            "title": str(req.get("title") or req_no).strip(),
            "raw_cases": [],
        }

    adhoc_groups: dict[str, dict[str, Any]] = {}
    unlinked_cases: list[dict[str, Any]] = []

    for tc in run.get("test_cases", []):
        src_reqs = [str(r).strip() for r in tc.get("source_req_ids", []) if str(r).strip()]
        primary = src_reqs[0] if src_reqs else "GEN-01"
        if primary in ordered_groups:
            ordered_groups[primary]["raw_cases"].append(tc)
        elif primary == "GEN-01":
            unlinked_cases.append(tc)
        else:
            bucket = adhoc_groups.setdefault(
                primary,
                {"req_no": primary, "title": primary, "raw_cases": []},
            )
            bucket["raw_cases"].append(tc)

    combined: list[dict[str, Any]] = [*ordered_groups.values(), *adhoc_groups.values()]
    if unlinked_cases:
        combined.append(
            {
                "req_no": "GEN-01",
                "title": "General / Unlinked Cases",
                "raw_cases": unlinked_cases,
            }
        )

    groups: list[dict[str, Any]] = []
    for grp in combined:
        raw_cases: list[dict[str, Any]] = grp["raw_cases"]
        highest_sev = min(
            (str(tc.get("severity", "medium")).lower() for tc in raw_cases),
            key=lambda s: _SEVERITY_ORDER.get(s, 99),
            default="medium",
        )
        feat_label, feat_hex, feat_light_hex = priority_info(highest_sev)

        rows: list[dict[str, Any]] = []
        for idx, tc in enumerate(raw_cases, start=1):
            exported_tc_id = f"{grp['req_no']}-{idx:02d}"
            ex = latest_exec.get(str(tc.get("id", "")))
            status, notes = _case_status_and_notes(tc, ex)
            dim = str(tc.get("dimension", "manual"))
            pos_neg = _POS_NEG_MAP.get(dim, "Custom")
            case_sev = str(tc.get("severity", "high")).lower()
            case_prio_label, case_prio_hex, _ = priority_info(case_sev)

            orig_id = str(tc.get("test_id", "")).strip()
            src_reqs = [str(r).strip() for r in tc.get("source_req_ids", []) if str(r).strip()]
            if orig_id and src_reqs:
                reference = f"{orig_id} ({', '.join(src_reqs)})"
            elif orig_id:
                reference = orig_id
            else:
                reference = ", ".join(src_reqs)

            tested_by = str(ex.get("worker_name", "")) if ex else ""
            exec_date = _format_date(ex.get("completed_at") or ex.get("started_at")) if ex else ""

            rows.append(
                {
                    "exported_tc_id": exported_tc_id,
                    "tc": tc,
                    "execution": ex,
                    "status": status,
                    "pos_neg": pos_neg,
                    "priority_label": case_prio_label,
                    "priority_hex": case_prio_hex,
                    "type": dim,
                    "precondition": str(tc.get("preconditions") or ""),
                    "steps": _format_steps(tc),
                    "expected_result": str(tc.get("expected_observable_assertion") or ""),
                    "tested_by": tested_by,
                    "execution_date": exec_date,
                    "notes": notes,
                    "reference": reference,
                    "feature_priority": feat_label,
                    "feature_priority_hex": feat_hex,
                }
            )

        groups.append(
            {
                "req_no": grp["req_no"],
                "title": grp["title"],
                "highest_severity": highest_sev,
                "priority_label": feat_label,
                "priority_hex": feat_hex,
                "priority_light_hex": feat_light_hex,
                "cases": rows,
            }
        )
    return groups


def _style_range(
    ws: Worksheet,
    min_col: int,
    min_row: int,
    max_col: int,
    max_row: int,
    *,
    fill_hex: str | None = None,
    font: Font | None = None,
    alignment: Alignment | None = None,
    border: Border | None = _BORDER_THIN,
) -> None:
    fill = _fill(fill_hex) if fill_hex else None
    for row in ws.iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col):
        for cell in row:
            if fill is not None:
                cell.fill = fill
            if font is not None:
                cell.font = font
            if alignment is not None:
                cell.alignment = alignment
            if border is not None:
                cell.border = border


def _build_test_script_sheet(
    ws: Worksheet,
    groups: list[dict[str, Any]],
) -> dict[str, int]:
    """Populate Sheet 2 `Test Script` and return `{req_no: group_header_row}`."""
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"

    for col_idx, header in enumerate(_TEST_SCRIPT_HEADERS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.fill = _fill("A4C2F4")
        cell.font = _FONT_BOLD
        cell.alignment = _ALIGN_CENTER
        cell.border = _BORDER_THIN
    ws.row_dimensions[1].height = 26

    group_rows: dict[str, int] = {}
    row_idx = 2

    for grp in groups:
        group_rows[grp["req_no"]] = row_idx
        ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=12)
        ws.cell(row=row_idx, column=1, value=f"-- {grp['req_no']}: {grp['title']} --")
        _style_range(
            ws,
            1,
            row_idx,
            13,
            row_idx,
            fill_hex="CFE2F3",
            font=_FONT_BOLD,
            alignment=_ALIGN_LEFT,
        )
        feat_cell = ws.cell(row=row_idx, column=14, value=grp["priority_label"])
        feat_cell.fill = _fill(grp["priority_hex"])
        feat_cell.font = _FONT_BOLD
        feat_cell.alignment = _ALIGN_CENTER
        feat_cell.border = _BORDER_THIN
        ws.row_dimensions[row_idx].height = 22
        row_idx += 1

        for item in grp["cases"]:
            values = (
                item["exported_tc_id"],
                str(item["tc"].get("title") or ""),
                item["pos_neg"],
                item["priority_label"],
                item["type"],
                item["precondition"],
                item["steps"],
                item["expected_result"],
                item["status"],
                item["tested_by"],
                item["execution_date"],
                item["notes"],
                item["reference"],
                item["feature_priority"],
            )
            for col_idx, val in enumerate(values, start=1):
                c = ws.cell(row=row_idx, column=col_idx, value=val)
                c.font = _FONT_BASE
                c.border = _BORDER_THIN
                c.alignment = _ALIGN_CENTER if col_idx in {1, 3, 4, 5, 9, 10, 11, 14} else _ALIGN_LEFT

            ws.cell(row=row_idx, column=4).fill = _fill(item["priority_hex"])
            ws.cell(row=row_idx, column=14).fill = _fill(item["feature_priority_hex"])

            status_fill = {
                "Passed": "D9EAD3",
                "Failed": "F4CCCC",
                "Not Tested": "EFEFEF",
                "Drop": "D9D2E9",
            }.get(item["status"])
            if status_fill:
                ws.cell(row=row_idx, column=9).fill = _fill(status_fill)

            ws.row_dimensions[row_idx].height = 36
            row_idx += 1

    last_row = max(1, row_idx - 1)
    ws.auto_filter.ref = f"A1:N{last_row}"

    if last_row >= 2:
        dv = DataValidation(
            type="list",
            formula1='"Passed,Failed,Not Tested,Drop"',
            allow_blank=True,
        )
        ws.add_data_validation(dv)
        dv.add(f"I2:I{last_row}")

    widths = {
        1: 16,
        2: 32,
        3: 11,
        4: 15,
        5: 15,
        6: 24,
        7: 38,
        8: 34,
        9: 13,
        10: 17,
        11: 14,
        12: 34,
        13: 24,
        14: 16,
    }
    for col_idx, width in widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    return group_rows


def _build_defect_list_sheet(
    ws: Worksheet,
    run: dict[str, Any],
    facts: dict[str, Any],
) -> None:
    """Populate Sheet 3 `Defect List`."""
    ws.views.sheetView[0].showGridLines = True

    ws.merge_cells("A3:B3")
    ws["A3"] = "Defect Summary"
    _style_range(ws, 1, 3, 2, 3, fill_hex="BDBDBD", font=_FONT_BOLD, alignment=_ALIGN_CENTER)

    summary_rows = (
        ("Total Defect", "=COUNTA(G18:G1000)", "C9DAF8"),
        ("Done", '=COUNTIF(G18:G1000,"Done")', "D9EAD3"),
        ("In Progress", '=COUNTIF(G18:G1000,"In Progress")', "FFF2CC"),
        ("Open", '=COUNTIF(G18:G1000,"Open")', "F4CCCC"),
        ("Dropped", '=COUNTIF(G18:G1000,"Dropped")', "D9D2E9"),
    )
    for offset, (label, formula, fill_hex) in enumerate(summary_rows, start=4):
        ws.cell(row=offset, column=1, value=label)
        _formula(ws, offset, 2, formula)
        _style_range(ws, 1, offset, 2, offset, fill_hex=fill_hex, font=_FONT_BOLD, alignment=_ALIGN_LEFT)
        ws.cell(row=offset, column=2).alignment = _ALIGN_CENTER

    for col_idx, header in enumerate(_DEFECT_HEADERS, start=1):
        c = ws.cell(row=17, column=col_idx, value=header)
        c.fill = _fill("A4C2F4")
        c.font = _FONT_BOLD
        c.alignment = _ALIGN_CENTER
        c.border = _BORDER_THIN
    ws.row_dimensions[17].height = 24

    exec_by_test_id: dict[str, dict[str, Any]] = {}
    for ex in run.get("executions", []):
        if ex.get("outcome") == "bug_detected":
            exec_by_test_id[str(ex.get("test_id", ""))] = ex

    defects = facts.get("defects", [])
    today_str = datetime.now(UTC).strftime("%Y-%m-%d")
    row_idx = 18
    for idx, defect in enumerate(defects, start=1):
        test_id = str(defect.get("test_id", ""))
        ex = exec_by_test_id.get(test_id)
        raised_date = (
            _format_date(ex.get("completed_at") or ex.get("started_at")) if ex else today_str
        ) or today_str

        note_parts: list[str] = []
        steps = defect.get("repro_steps") or []
        if steps:
            note_parts.append("Repro Steps:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))
        console_errs = defect.get("console_errors") or []
        if console_errs:
            note_parts.append("Console Errors:\n" + "\n".join(f"- {e}" for e in console_errs))
        api_checks = defect.get("api_check_results") or []
        if api_checks:
            api_summary = _format_api_check_notes(api_checks)
            if api_summary:
                note_parts.append(f"API Assertions:\n{api_summary}")
        api_errors = defect.get("api_errors") or []
        if api_errors:
            api_err_summary = _format_api_error_notes(api_errors)
            if api_err_summary:
                note_parts.append(f"Failing API Calls:\n{api_err_summary}")
        db_checks = defect.get("db_check_results") or []
        if db_checks:
            db_summary = _format_db_check_notes(db_checks)
            if db_summary:
                note_parts.append(f"Database Checks:\n{db_summary}")
        if defect.get("screenshot_path"):
            note_parts.append(f"Screenshot: {defect['screenshot_path']}")

        description = f"[{test_id}] {defect.get('title', '')} ({defect.get('severity', '')}) - {defect.get('evidence_summary', '')}".strip()
        row_vals = (
            idx,
            description,
            "",
            raised_date,
            "",
            "",
            "Open",
            "\n\n".join(note_parts),
        )
        for col_idx, val in enumerate(row_vals, start=1):
            c = ws.cell(row=row_idx, column=col_idx, value=val)
            c.font = _FONT_BASE
            c.border = _BORDER_THIN
            c.alignment = _ALIGN_CENTER if col_idx in {1, 3, 4, 5, 6, 7} else _ALIGN_LEFT
        ws.cell(row=row_idx, column=7).fill = _fill("F4CCCC")
        ws.row_dimensions[row_idx].height = 60
        row_idx += 1

    last_defect_row = max(100, row_idx - 1)
    dv = DataValidation(
        type="list",
        formula1='"Open,In Progress,Done,Dropped"',
        allow_blank=True,
    )
    ws.add_data_validation(dv)
    dv.add(f"G18:G{last_defect_row}")

    widths = {1: 8, 2: 44, 3: 22, 4: 14, 5: 14, 6: 20, 7: 15, 8: 54}
    for col_idx, width in widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width


def _build_rtm_sheet(
    ws: Worksheet,
    run: dict[str, Any],
    groups: list[dict[str, Any]],
    group_rows: dict[str, int],
    *,
    project_name: str,
    project_no: str,
    created_by: str,
) -> None:
    """Populate Sheet 1 `RTM`."""
    ws.views.sheetView[0].showGridLines = True

    resolved_project = project_name.strip() or str(run.get("title") or run.get("id") or "")
    meta_rows = (
        (1, "Project Name", resolved_project),
        (3, "Project No", project_no.strip()),
        (5, "Created By", created_by.strip()),
    )
    for start_r, label, value in meta_rows:
        end_r = start_r + 1
        ws.merge_cells(start_row=start_r, start_column=1, end_row=end_r, end_column=1)
        ws.merge_cells(start_row=start_r, start_column=2, end_row=end_r, end_column=2)
        ws.cell(row=start_r, column=1, value=label)
        ws.cell(row=start_r, column=2, value=value)
        _style_range(ws, 1, start_r, 1, end_r, fill_hex="CFE2F3", font=_FONT_BOLD, alignment=_ALIGN_LEFT)
        _style_range(ws, 2, start_r, 2, end_r, fill_hex="FFFFFF", font=_FONT_BASE, alignment=_ALIGN_LEFT)

    # Legend Feature Priority in D1:I5
    ws.merge_cells("D1:E1")
    ws.merge_cells("F1:I1")
    ws["D1"] = "Legend Feature Priority"
    ws["F1"] = "Priority Definition"
    _style_range(ws, 4, 1, 9, 1, fill_hex="BDBDBD", font=_FONT_BOLD, alignment=_ALIGN_CENTER)

    for offset, (_, label, strong_hex, light_hex, definition) in enumerate(PRIORITY_LEVELS, start=2):
        ws.merge_cells(start_row=offset, start_column=4, end_row=offset, end_column=5)
        ws.merge_cells(start_row=offset, start_column=6, end_row=offset, end_column=9)
        ws.cell(row=offset, column=4, value=label)
        ws.cell(row=offset, column=6, value=definition)
        _style_range(ws, 4, offset, 5, offset, fill_hex=strong_hex, font=_FONT_BOLD, alignment=_ALIGN_CENTER)
        _style_range(ws, 6, offset, 9, offset, fill_hex=light_hex, font=_FONT_BASE, alignment=_ALIGN_LEFT)

    # RTM table rows 27..last (compute last row before building summary formulas)
    ws.merge_cells("A24:H25")
    ws["A24"] = "Requirement Traceability Matrix"
    _style_range(ws, 1, 24, 8, 25, fill_hex="C9DAF8", font=_FONT_BANNER, alignment=_ALIGN_CENTER)

    rtm_headers = (
        "Req No",
        "Requirement",
        "Total Case",
        "Passed",
        "Failed",
        "Not Tested",
        "Drop",
        "Completeness",
        "Priority",
    )
    for col_idx, header in enumerate(rtm_headers, start=1):
        c = ws.cell(row=26, column=col_idx, value=header)
        c.fill = _fill("A4C2F4")
        c.font = _FONT_BOLD
        c.alignment = _ALIGN_CENTER
        c.border = _BORDER_THIN
    ws.row_dimensions[26].height = 24

    r = 27
    for grp in groups:
        req_no = grp["req_no"]
        ws.cell(row=r, column=1, value=req_no)
        req_cell = ws.cell(row=r, column=2, value=f"{req_no} - {grp['title']}")
        target_row = group_rows.get(req_no, 1)
        req_cell.hyperlink = Hyperlink(
            ref=req_cell.coordinate,
            location=f"'Test Script'!A{target_row}",
        )
        _formula(ws, r, 3, f'=COUNTIFS(\'Test Script\'!A:A,$A{r}&"-*")')
        _formula(ws, r, 4, f'=COUNTIFS(\'Test Script\'!A:A,$A{r}&"-*",\'Test Script\'!I:I,"Passed")')
        _formula(ws, r, 5, f'=COUNTIFS(\'Test Script\'!A:A,$A{r}&"-*",\'Test Script\'!I:I,"Failed")')
        _formula(ws, r, 6, f'=COUNTIFS(\'Test Script\'!A:A,$A{r}&"-*",\'Test Script\'!I:I,"Not Tested")')
        _formula(ws, r, 7, f'=COUNTIFS(\'Test Script\'!A:A,$A{r}&"-*",\'Test Script\'!I:I,"Drop")')
        _formula(
            ws,
            r,
            8,
            f'=IF(C{r}-G{r}=0,"0%",REPT("█",ROUND((D{r}/(C{r}-G{r}))*10,0))'
            f'&" "&TEXT(D{r}/(C{r}-G{r}),"0%")&" "&REPT("░",10-ROUND((D{r}/(C{r}-G{r}))*10,0)))',
        )
        prio_cell = ws.cell(row=r, column=9, value=grp["priority_label"])

        _style_range(ws, 1, r, 9, r, font=_FONT_BASE, alignment=_ALIGN_CENTER)
        req_cell.font = _FONT_LINK
        req_cell.alignment = _ALIGN_LEFT
        ws.cell(row=r, column=1).alignment = _ALIGN_LEFT
        prio_cell.fill = _fill(grp["priority_hex"])
        prio_cell.font = _FONT_BOLD
        ws.row_dimensions[r].height = 22
        r += 1

    last_rtm_row = max(27, r - 1)

    # Status Summary in A9:C21
    ws["A9"] = "Status"
    ws["B9"] = "Count"
    ws["C9"] = "%"
    _style_range(ws, 1, 9, 3, 9, fill_hex="BDBDBD", font=_FONT_BOLD, alignment=_ALIGN_CENTER)

    summary_defs = (
        (10, "Total Case", f"=SUM(C27:C{last_rtm_row})", "=IF($B$10=0,0,B10/$B$10)", "C9DAF8"),
        (12, "Passed", f"=SUM(D27:D{last_rtm_row})", "=IF($B$10=0,0,B12/$B$10)", "D9EAD3"),
        (14, "Failed", f"=SUM(E27:E{last_rtm_row})", "=IF($B$10=0,0,B14/$B$10)", "F4CCCC"),
        (16, "Not Tested", f"=SUM(F27:F{last_rtm_row})", "=IF($B$10=0,0,B16/$B$10)", "EFEFEF"),
        (18, "Drop", f"=SUM(G27:G{last_rtm_row})", "=IF($B$10=0,0,B18/$B$10)", "D9D2E9"),
        (20, "Defect", "=COUNTA('Defect List'!B18:B1000)", "", "FFF2CC"),
    )
    for start_r, label, count_formula, pct_formula, fill_hex in summary_defs:
        end_r = start_r + 1
        for col in (1, 2, 3):
            ws.merge_cells(start_row=start_r, start_column=col, end_row=end_r, end_column=col)
        ws.cell(row=start_r, column=1, value=label)
        _formula(ws, start_r, 2, count_formula)
        _formula(ws, start_r, 3, pct_formula)
        _style_range(ws, 1, start_r, 3, end_r, fill_hex=fill_hex, font=_FONT_BOLD, alignment=_ALIGN_CENTER)
        ws.cell(row=start_r, column=1).alignment = _ALIGN_LEFT
        if pct_formula:
            ws.cell(row=start_r, column=3).number_format = "0.0%"

    # Clean 4-row helper range L12:M15 for PieChart (zero blank slices)
    helper_rows = (
        (12, "Passed", "=B12", "93C47D"),
        (13, "Failed", "=B14", "E06666"),
        (14, "Not Tested", "=B16", "B7B7B7"),
        (15, "Drop", "=B18", "B4A7D6"),
    )
    for row_num, label, formula, _ in helper_rows:
        lbl_cell = ws.cell(row=row_num, column=12, value=label)
        val_cell = _formula(ws, row_num, 13, formula)
        lbl_cell.font = Font(name=_FONT_FAMILY, size=9, color="6B7280")
        val_cell.font = Font(name=_FONT_FAMILY, size=9, color="6B7280")

    chart = PieChart()
    chart.title = "Total"
    data_ref = Reference(ws, min_col=13, min_row=12, max_row=15)
    labels_ref = Reference(ws, min_col=12, min_row=12, max_row=15)
    chart.add_data(data_ref, titles_from_data=False)
    chart.set_categories(labels_ref)
    chart.width = 11.5
    chart.height = 7.0
    if chart.series:
        series = chart.series[0]
        for idx, (_, _, _, slice_hex) in enumerate(helper_rows):
            pt = DataPoint(idx=idx)
            pt.graphicalProperties.solidFill = slice_hex
            series.data_points.append(pt)
    ws.add_chart(chart, "D8")

    widths = {
        1: 18,
        2: 38,
        3: 13,
        4: 13,
        5: 13,
        6: 13,
        7: 13,
        8: 26,
        9: 16,
        12: 12,
        13: 10,
    }
    for col_idx, width in widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width


def _build_note_sheet(
    ws: Worksheet,
    run: dict[str, Any],
    facts: dict[str, Any],
) -> None:
    """Populate Sheet 4 `Note` with summary, assumptions/spec notes, gaps, and priority legend."""
    ws.views.sheetView[0].showGridLines = True

    ws.merge_cells("A1:D1")
    ws["A1"] = "SIT Script Summary & Notes"
    _style_range(ws, 1, 1, 4, 1, fill_hex="C9DAF8", font=_FONT_BANNER, alignment=_ALIGN_LEFT)
    ws.row_dimensions[1].height = 28

    c = facts["counts"]
    summary_items = (
        ("Run Title", str(run.get("title") or run.get("id") or "")),
        ("Target URL", str(run.get("target_url") or "")),
        ("Verdict", str(facts.get("verdict", ""))),
        ("Verdict Reason", str(facts.get("verdict_reason", ""))),
        (
            "Execution Counts",
            (
                f"Total: {c['total_cases']} | Approved: {c['approved_cases']} | Executed: {c['executed']} | "
                f"Passed: {c['passed']} | Failed: {c['failed']} | Blocked: {c['blocked']} | "
                f"Skipped: {c['skipped']} | Pass Rate: {c['pass_rate']}%"
            ),
        ),
    )
    row_idx = 3
    for label, val in summary_items:
        ws.merge_cells(start_row=row_idx, start_column=2, end_row=row_idx, end_column=4)
        ws.cell(row=row_idx, column=1, value=label)
        ws.cell(row=row_idx, column=2, value=val)
        _style_range(ws, 1, row_idx, 1, row_idx, fill_hex="CFE2F3", font=_FONT_BOLD, alignment=_ALIGN_LEFT)
        _style_range(ws, 2, row_idx, 4, row_idx, fill_hex="FFFFFF", font=_FONT_BASE, alignment=_ALIGN_LEFT)
        ws.row_dimensions[row_idx].height = 22
        row_idx += 1

    row_idx += 1
    ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=4)
    ws.cell(row=row_idx, column=1, value="Open Items & Spec Assumptions")
    _style_range(ws, 1, row_idx, 4, row_idx, fill_hex="A4C2F4", font=_FONT_BOLD, alignment=_ALIGN_LEFT)
    row_idx += 1

    for col_idx, h in enumerate(("Source", "Kind / Severity", "Label / Item", "Detail / Reason"), start=1):
        ws.cell(row=row_idx, column=col_idx, value=h)
    _style_range(ws, 1, row_idx, 4, row_idx, fill_hex="EFEFEF", font=_FONT_BOLD, alignment=_ALIGN_CENTER)
    row_idx += 1

    open_rows: list[tuple[str, str, str, str]] = []
    for note in run.get("spec_notes", []):
        open_rows.append(
            (
                "Spec Note",
                str(note.get("kind", "assumption")),
                str(note.get("label", "")),
                str(note.get("detail", "")),
            )
        )
    for gap in facts.get("coverage_gaps", []):
        open_rows.append(
            (
                "Coverage Gap",
                str(gap.get("severity", "medium")),
                f"{gap.get('test_id', '')} - {gap.get('title', '')}".strip(" -"),
                str(gap.get("reason", "")),
            )
        )

    if not open_rows:
        ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=4)
        ws.cell(row=row_idx, column=1, value="No open items, spec assumptions, or coverage gaps.")
        _style_range(ws, 1, row_idx, 4, row_idx, font=_FONT_BASE, alignment=_ALIGN_LEFT)
        row_idx += 1
    else:
        for src, kind_sev, lbl, detail in open_rows:
            for col_idx, val in enumerate((src, kind_sev, lbl, detail), start=1):
                ws.cell(row=row_idx, column=col_idx, value=val)
            _style_range(ws, 1, row_idx, 4, row_idx, font=_FONT_BASE, alignment=_ALIGN_LEFT)
            ws.row_dimensions[row_idx].height = 28
            row_idx += 1

    row_idx += 1
    ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=4)
    ws.cell(row=row_idx, column=1, value="Legend: Feature Priority")
    _style_range(ws, 1, row_idx, 4, row_idx, fill_hex="BDBDBD", font=_FONT_BOLD, alignment=_ALIGN_LEFT)
    row_idx += 1

    for _, label, strong_hex, light_hex, definition in PRIORITY_LEVELS:
        ws.merge_cells(start_row=row_idx, start_column=2, end_row=row_idx, end_column=4)
        ws.cell(row=row_idx, column=1, value=label)
        ws.cell(row=row_idx, column=2, value=definition)
        _style_range(ws, 1, row_idx, 1, row_idx, fill_hex=strong_hex, font=_FONT_BOLD, alignment=_ALIGN_CENTER)
        _style_range(ws, 2, row_idx, 4, row_idx, fill_hex=light_hex, font=_FONT_BASE, alignment=_ALIGN_LEFT)
        ws.row_dimensions[row_idx].height = 22
        row_idx += 1

    for col_idx, width in {1: 20, 2: 20, 3: 32, 4: 58}.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width


def export_xlsx(
    run: dict[str, Any],
    *,
    project_name: str = "",
    project_no: str = "",
    created_by: str = "",
) -> bytes:
    """Render the 4-sheet SIT workbook (`RTM`, `Test Script`, `Defect List`, `Note`)."""
    facts = run.get("signoff") or compute_signoff_facts(run)
    groups = group_test_cases_by_requirement(run)

    wb = Workbook()
    ws_rtm = wb.active
    assert ws_rtm is not None
    ws_rtm.title = "RTM"
    ws_script = wb.create_sheet("Test Script")
    ws_defects = wb.create_sheet("Defect List")
    ws_notes = wb.create_sheet("Note")

    group_rows = _build_test_script_sheet(ws_script, groups)
    _build_defect_list_sheet(ws_defects, run, facts)
    _build_rtm_sheet(
        ws_rtm,
        run,
        groups,
        group_rows,
        project_name=project_name,
        project_no=project_no,
        created_by=created_by,
    )
    _build_note_sheet(ws_notes, run, facts)
    _neutralize_formulas(wb)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_csv(run: dict[str, Any]) -> str:
    """Render UTF-8 BOM CSV containing all `Test Script` rows."""
    groups = group_test_cases_by_requirement(run)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(_TEST_SCRIPT_HEADERS)
    for grp in groups:
        for item in grp["cases"]:
            row = (
                item["exported_tc_id"],
                str(item["tc"].get("title") or ""),
                item["pos_neg"],
                item["priority_label"],
                item["type"],
                item["precondition"],
                item["steps"],
                item["expected_result"],
                item["status"],
                item["tested_by"],
                item["execution_date"],
                item["notes"],
                item["reference"],
                item["feature_priority"],
            )
            writer.writerow([_csv_safe(v) for v in row])
    return "\ufeff" + buf.getvalue()
