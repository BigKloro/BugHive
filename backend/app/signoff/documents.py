"""Sign-Off Summary & Screenshot Evidence document generators (.docx and .pdf)."""

from __future__ import annotations

import asyncio
import base64
import html
import io
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from PIL import Image
from playwright.async_api import async_playwright
from playwright.sync_api import sync_playwright

from app.signoff.export_sheet import group_test_cases_by_requirement
from app.signoff.generator import compute_signoff_facts

_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_IMAGE_MIME_BY_SUFFIX = {
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
_VERDICT_COLORS = {
    "GO": ("D9EAD3", "166534", "GO"),
    "CONDITIONAL_GO": ("FFF2CC", "92400E", "CONDITIONAL GO"),
    "NO_GO": ("F4CCCC", "991B1B", "NO-GO"),
}
_STATUS_FILL_HEX = {
    "PASSED": "D9EAD3",
    "Passed": "D9EAD3",
    "PASS": "D9EAD3",
    "FAILED": "F4CCCC",
    "Failed": "F4CCCC",
    "FAIL": "F4CCCC",
    "BLOCKED": "FFF2CC",
    "NOT_RUN": "EFEFEF",
    "Not Tested": "EFEFEF",
    "Drop": "D9D2E9",
}
_APPROVAL_ROLES: tuple[str, ...] = (
    "QA Lead",
    "Engineering Lead",
    "BA / PO",
    "Release Manager",
)


def _resolve_screenshot(
    artifacts_dir: Path,
    run_id: str,
    rel_path: str | None,
) -> Path | None:
    """Resolve screenshot path strictly inside `(artifacts_dir / run_id).resolve()`."""
    if not rel_path or not _SAFE_RUN_ID_RE.match(run_id):
        return None
    raw = str(rel_path).strip()
    if not raw or raw.startswith(("/", "\\")):
        return None
    if Path(raw).is_absolute() or (len(raw) >= 2 and raw[1] == ":"):
        return None

    norm = raw.replace("\\", "/").removeprefix(f"artifacts/{run_id}/")

    root = artifacts_dir.resolve()
    run_root = (root / run_id).resolve()
    target = (run_root / norm).resolve()
    if (
        not run_root.is_relative_to(root)
        or not target.is_relative_to(run_root)
        or target.suffix.lower() not in _IMAGE_MIME_BY_SUFFIX
        or not target.is_file()
    ):
        return None
    return target


def _sync_html_to_pdf(html_content: str) -> bytes:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(html_content, wait_until="load")
            return page.pdf(
                format="A4",
                print_background=True,
                margin={"top": "16mm", "right": "14mm", "bottom": "16mm", "left": "14mm"},
            )
        finally:
            browser.close()


async def _html_to_pdf(html_content: str) -> bytes:
    """Render HTML to PDF bytes using Playwright Chromium, safe on Windows event loops."""
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(html_content, wait_until="load")
                return await page.pdf(
                    format="A4",
                    print_background=True,
                    margin={"top": "16mm", "right": "14mm", "bottom": "16mm", "left": "14mm"},
                )
            finally:
                await browser.close()
    except NotImplementedError:
        # Windows SelectorEventLoop (e.g. uvicorn) cannot spawn subprocesses directly.
        return await asyncio.to_thread(_sync_html_to_pdf, html_content)


def _set_cell_shading(cell: Any, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(existing)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tc_pr.append(shd)


def _set_cell_margins(
    cell: Any,
    *,
    top: int = 80,
    bottom: int = 80,
    left: int = 120,
    right: int = 120,
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(existing)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def _configure_doc(doc: Document) -> None:
    for section in doc.sections:
        section.top_margin = Inches(0.7)
        section.bottom_margin = Inches(0.7)
        section.left_margin = Inches(0.75)
        section.right_margin = Inches(0.75)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10)
    normal.font.color.rgb = RGBColor(0x1F, 0x29, 0x37)


def _add_styled_table(
    doc: Document,
    headers: tuple[str, ...],
    rows: list[tuple[str, ...]],
    *,
    header_fill: str = "E5E7EB",
    status_col: int | None = None,
) -> Any:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr_cells = table.rows[0].cells
    for idx, text in enumerate(headers):
        cell = hdr_cells[idx]
        cell.text = ""
        p = cell.paragraphs[0]
        r = p.add_run(text)
        r.bold = True
        r.font.size = Pt(9.5)
        _set_cell_shading(cell, header_fill)
        _set_cell_margins(cell)

    for row_data in rows:
        row_cells = table.add_row().cells
        for idx, val in enumerate(row_data):
            cell = row_cells[idx]
            cell.text = ""
            p = cell.paragraphs[0]
            r = p.add_run(str(val))
            r.font.size = Pt(9)
            _set_cell_margins(cell)
            if status_col is not None and idx == status_col:
                fill = _STATUS_FILL_HEX.get(str(val))
                if fill:
                    _set_cell_shading(cell, fill)
                    r.bold = True
    return table


def _meta_fields(
    run: dict[str, Any],
    *,
    project_name: str,
    project_no: str,
    created_by: str,
    generated_at: str | None = None,
) -> list[tuple[str, str]]:
    resolved_name = project_name.strip() or str(run.get("title") or run.get("id") or "SIT Run")
    return [
        ("Project Name", resolved_name),
        ("Project No", project_no.strip() or "-"),
        ("Created By", created_by.strip() or "-"),
        ("Run ID", str(run.get("id", "-"))),
        ("Target URL", str(run.get("target_url", "-"))),
        ("Generated At", generated_at or datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")),
    ]


def _add_metadata_table(doc: Document, meta: list[tuple[str, str]]) -> None:
    table = doc.add_table(rows=len(meta), cols=2)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for row_idx, (label, val) in enumerate(meta):
        cells = table.rows[row_idx].cells
        cells[0].text = ""
        r0 = cells[0].paragraphs[0].add_run(label)
        r0.bold = True
        r0.font.size = Pt(9.5)
        _set_cell_shading(cells[0], "F3F4F6")
        _set_cell_margins(cells[0])

        cells[1].text = ""
        r1 = cells[1].paragraphs[0].add_run(val)
        r1.font.size = Pt(9.5)
        _set_cell_margins(cells[1])


def _webp_or_image_to_png_bytes(path: Path) -> bytes:
    with Image.open(path) as img:
        converted = img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img.convert("RGB")
        buf = io.BytesIO()
        converted.save(buf, format="PNG")
        return buf.getvalue()


def _select_screenshots(
    ex: dict[str, Any],
    screenshot_mode: Literal["all", "key"],
) -> list[tuple[str, str]]:
    """Return list of `(caption, rel_path)` pairs for an execution."""
    trajectory: list[dict[str, Any]] = ex.get("trajectory", [])
    final_path = ex.get("final_screenshot_path")

    if screenshot_mode == "key":
        if final_path:
            return [("Final Screenshot", str(final_path))]
        shots = [
            (f"Step {s.get('step', '?')} ({s.get('action', '')})", str(s["screenshot_path"]))
            for s in trajectory
            if s.get("screenshot_path")
        ]
        return [shots[-1]] if shots else []

    selected: list[tuple[str, str]] = []
    seen_paths: set[str] = set()
    for step_rec in trajectory:
        sp = step_rec.get("screenshot_path")
        if sp:
            sp_str = str(sp)
            caption = (
                f"Step {step_rec.get('step', '?')}: {step_rec.get('action', '')} "
                f"{step_rec.get('target') or ''}"
            ).strip()
            selected.append((caption, sp_str))
            seen_paths.add(sp_str)
    if final_path and str(final_path) not in seen_paths:
        selected.append(("Final Screenshot", str(final_path)))
    return selected


# ---------------------------------------------------------------- Sign-Off Summary (.docx / .pdf)


def render_signoff_docx(
    run: dict[str, Any],
    report: dict[str, Any],
    *,
    project_name: str = "",
    project_no: str = "",
    created_by: str = "",
) -> bytes:
    """Render the formal SIT Sign-Off Summary document as `.docx` bytes."""
    doc = Document()
    _configure_doc(doc)

    title_text = project_name.strip() or str(run.get("title") or run.get("id") or "SIT Run")
    heading = doc.add_heading(f"SIT Sign-Off Summary: {title_text}", level=0)
    heading.runs[0].font.color.rgb = RGBColor(0x11, 0x18, 0x27)

    _add_metadata_table(
        doc,
        _meta_fields(
            run,
            project_name=project_name,
            project_no=project_no,
            created_by=created_by,
            generated_at=str(report.get("generated_at") or ""),
        ),
    )
    doc.add_paragraph()

    verdict_key = str(report.get("verdict", "NO_GO"))
    bg_hex, fg_hex, verdict_label = _VERDICT_COLORS.get(verdict_key, _VERDICT_COLORS["NO_GO"])
    v_table = doc.add_table(rows=1, cols=1)
    v_table.style = "Table Grid"
    v_cell = v_table.rows[0].cells[0]
    _set_cell_shading(v_cell, bg_hex)
    _set_cell_margins(v_cell, top=140, bottom=140, left=160, right=160)
    vp = v_cell.paragraphs[0]
    vr = vp.add_run(f"VERDICT: {verdict_label}")
    vr.bold = True
    vr.font.size = Pt(14)
    vr.font.color.rgb = RGBColor.from_string(fg_hex)
    vp2 = v_cell.add_paragraph()
    vp2.add_run(str(report.get("verdict_reason", ""))).font.size = Pt(10)

    doc.add_heading("KPI Summary", level=1)
    c = report["counts"]
    _add_styled_table(
        doc,
        ("Total", "Approved", "Executed", "Passed", "Failed", "Blocked", "Skipped", "Pass Rate"),
        [
            (
                str(c["total_cases"]),
                str(c["approved_cases"]),
                str(c["executed"]),
                str(c["passed"]),
                str(c["failed"]),
                str(c["blocked"]),
                str(c["skipped"]),
                f"{c['pass_rate']}%",
            )
        ],
        header_fill="CFE2F3",
    )

    doc.add_heading("Executive Summary & Release Recommendation", level=1)
    for bullet in report.get("executive_summary", []):
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(str(bullet))
    rec_p = doc.add_paragraph()
    rec_lbl = rec_p.add_run("Release Recommendation: ")
    rec_lbl.bold = True
    rec_p.add_run(str(report.get("release_recommendation_note", "")))

    doc.add_heading("Requirement Traceability Matrix", level=1)
    rtm_rows = [
        (
            str(r["req_id"]),
            str(r["title"]),
            ", ".join(r.get("test_ids", [])) or "-",
            str(r["status"]),
        )
        for r in report.get("rtm", [])
    ]
    if rtm_rows:
        _add_styled_table(
            doc,
            ("Req ID", "Requirement Title", "Linked Test Cases", "Status"),
            rtm_rows,
            header_fill="CFE2F3",
            status_col=3,
        )
    else:
        doc.add_paragraph("No requirements recorded for this run.")

    doc.add_heading("Defect Log", level=1)
    defects = report.get("defects", [])
    if not defects:
        doc.add_paragraph("No defects detected.")
    else:
        defect_rows = [
            (
                str(d.get("test_id", "")),
                str(d.get("title", "")),
                str(d.get("severity", "")).upper(),
                str(d.get("evidence_summary", "")),
                "\n".join(f"{i}. {s}" for i, s in enumerate(d.get("repro_steps", []), 1)),
            )
            for d in defects
        ]
        _add_styled_table(
            doc,
            ("Test ID", "Title", "Severity", "Observed Evidence", "Steps to Reproduce"),
            defect_rows,
            header_fill="F4CCCC",
        )

    doc.add_heading("Coverage Gaps & BA Assumptions", level=1)
    gaps = report.get("coverage_gaps", [])
    spec_notes = run.get("spec_notes", [])
    if gaps:
        _add_styled_table(
            doc,
            ("Item ID", "Title", "Severity", "Gap Reason"),
            [
                (
                    str(g.get("test_id", "")),
                    str(g.get("title", "")),
                    str(g.get("severity", "")).upper(),
                    str(g.get("reason", "")),
                )
                for g in gaps
            ],
            header_fill="FFF2CC",
        )
    else:
        doc.add_paragraph("No execution coverage gaps identified.")

    if spec_notes:
        doc.add_paragraph()
        _add_styled_table(
            doc,
            ("Kind", "Assumption / Note", "Detail"),
            [
                (
                    str(n.get("kind", "assumption")),
                    str(n.get("label", "")),
                    str(n.get("detail", "")),
                )
                for n in spec_notes
            ],
            header_fill="E5E7EB",
        )
    else:
        doc.add_paragraph("No BA assumptions or spec notes recorded.")

    doc.add_heading("Formal Sign-Off Approval", level=1)
    _add_styled_table(
        doc,
        ("Role", "Name", "Decision (Approve / Conditional / Reject)", "Signature & Date"),
        [(role, "", "", "") for role in _APPROVAL_ROLES],
        header_fill="CFE2F3",
    )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


_BASE_PRINT_CSS = """
  @page { size: A4; margin: 16mm 14mm; }
  * { box-sizing: border-box; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    color: #1f2937;
    font-size: 10pt;
    line-height: 1.45;
    margin: 0;
  }
  h1 { font-size: 17pt; margin: 0 0 10px 0; color: #111827; }
  h2 { font-size: 12pt; margin: 18px 0 8px 0; color: #111827; border-bottom: 1px solid #d1d5db; padding-bottom: 3px; }
  h3 { font-size: 10.5pt; margin: 10px 0 4px 0; color: #1f2937; }
  table { width: 100%; border-collapse: collapse; margin: 8px 0 12px 0; font-size: 9pt; }
  th, td { border: 1px solid #d1d5db; padding: 6px 8px; text-align: left; vertical-align: top; }
  th { background: #eef2f7; font-weight: 600; color: #111827; }
  .meta-table th { width: 150px; background: #f3f4f6; }
  .verdict-banner {
    padding: 12px 14px;
    border-radius: 6px;
    border: 1px solid #d1d5db;
    margin: 12px 0;
    break-inside: avoid;
  }
  .verdict-title { font-size: 13pt; font-weight: 700; margin-bottom: 4px; }
  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 8px;
    margin: 8px 0 12px 0;
    break-inside: avoid;
  }
  .kpi-card {
    border: 1px solid #d1d5db;
    border-radius: 5px;
    padding: 7px 9px;
    background: #fafafa;
  }
  .kpi-label { font-size: 8pt; color: #6b7280; text-transform: uppercase; }
  .kpi-value { font-size: 12.5pt; font-weight: 700; color: #111827; }
  .badge {
    display: inline-block;
    padding: 2px 7px;
    border-radius: 4px;
    font-size: 8.5pt;
    font-weight: 600;
  }
  .st-PASSED, .st-Passed, .st-PASS { background: #d9ead3; color: #166534; }
  .st-FAILED, .st-Failed, .st-FAIL { background: #f4cccc; color: #991b1b; }
  .st-BLOCKED { background: #fff2cc; color: #92400e; }
  .st-NOT_RUN, .st-NotTested { background: #efefef; color: #374151; }
  .st-Drop { background: #d9d2e9; color: #4c1d95; }
  .card {
    border: 1px solid #d1d5db;
    border-radius: 6px;
    padding: 10px 12px;
    margin-bottom: 12px;
    break-inside: avoid;
  }
  .shot-box { margin: 8px 0; break-inside: avoid; }
  .shot-box img { max-width: 100%; max-height: 320px; border: 1px solid #d1d5db; border-radius: 4px; }
  .shot-caption { font-size: 8.5pt; color: #4b5563; margin-top: 3px; }
  .muted { color: #6b7280; font-style: italic; }
  ul { margin: 6px 0; padding-left: 18px; }
"""


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _format_db_sample_rows(sample_rows: list[dict[str, Any]], max_rows: int = 3) -> str:
    if not sample_rows:
        return "-"
    rendered: list[str] = []
    for row in sample_rows[:max_rows]:
        if isinstance(row, dict):
            rendered.append(", ".join(f"{k}={v}" for k, v in row.items()))
        else:
            rendered.append(str(row))
    joined = " | ".join(rendered)
    return joined if len(joined) <= 240 else f"{joined[:237]}..."


def _format_matched_api_call(chk: dict[str, Any]) -> str:
    method = str(chk.get("matched_method") or "").strip().upper()
    path = str(chk.get("matched_path") or "").strip()
    status = chk.get("matched_status")
    step = chk.get("matched_step")
    if not method and not path:
        return "-"
    base = f"{method} {path}".strip()
    if status is not None:
        base = f"{base} -> {status}"
    if step:
        base = f"{base} (Step {step})"
    return base


def _select_notable_api_logs(
    api_logs: list[dict[str, Any]],
    *,
    limit: int = 15,
) -> list[dict[str, Any]]:
    """Return failing (4xx/5xx or not ok) and mutation (non-GET) API logs, capped at `limit`."""
    indexed_notable: list[tuple[int, bool, dict[str, Any]]] = []
    for idx, log in enumerate(api_logs):
        if not isinstance(log, dict):
            continue
        try:
            status = int(log.get("status", 200))
        except (TypeError, ValueError):
            status = 200
        is_error = (not log.get("ok", True)) or status >= 400
        is_mutation = str(log.get("method") or "GET").upper() != "GET"
        if is_error or is_mutation:
            indexed_notable.append((idx, is_error, log))
    if len(indexed_notable) <= limit:
        return [item[2] for item in indexed_notable]
    # Prioritize failing responses first, then fill remaining slots with mutations, preserving order.
    errors = [item for item in indexed_notable if item[1]][:limit]
    remaining = limit - len(errors)
    mutations = [item for item in indexed_notable if not item[1]][:remaining]
    chosen = sorted([*errors, *mutations], key=lambda item: item[0])
    return [item[2] for item in chosen]


def _truncate_api_excerpt(raw: Any, max_chars: int = 200) -> str:
    cleaned = " ".join(str(raw or "").split())
    if not cleaned:
        return "-"
    return cleaned if len(cleaned) <= max_chars else f"{cleaned[: max_chars - 3]}..."


def _format_api_latency(raw: Any) -> str:
    try:
        return f"{round(float(raw or 0.0))} ms"
    except (TypeError, ValueError):
        return "0 ms"


def _status_badge(status: str) -> str:
    css_cls = "st-" + status.replace(" ", "")
    return f'<span class="badge {_esc(css_cls)}">{_esc(status)}</span>'


def _meta_html(meta: list[tuple[str, str]]) -> str:
    rows = "".join(
        f"<tr><th>{_esc(k)}</th><td>{_esc(v)}</td></tr>" for k, v in meta
    )
    return f'<table class="meta-table">{rows}</table>'


async def render_signoff_pdf(
    run: dict[str, Any],
    report: dict[str, Any],
    *,
    project_name: str = "",
    project_no: str = "",
    created_by: str = "",
) -> bytes:
    """Render the formal SIT Sign-Off Summary document as PDF bytes."""
    title_text = project_name.strip() or str(run.get("title") or run.get("id") or "SIT Run")
    meta_html = _meta_html(
        _meta_fields(
            run,
            project_name=project_name,
            project_no=project_no,
            created_by=created_by,
            generated_at=str(report.get("generated_at") or ""),
        )
    )

    verdict_key = str(report.get("verdict", "NO_GO"))
    bg_hex, fg_hex, verdict_label = _VERDICT_COLORS.get(verdict_key, _VERDICT_COLORS["NO_GO"])
    verdict_html = (
        f'<div class="verdict-banner" style="background:#{bg_hex}; border-color:#{fg_hex}44;">'
        f'<div class="verdict-title" style="color:#{fg_hex};">VERDICT: {_esc(verdict_label)}</div>'
        f"<div>{_esc(report.get('verdict_reason', ''))}</div>"
        "</div>"
    )

    c = report["counts"]
    kpis = (
        ("Total Cases", c["total_cases"]),
        ("Approved", c["approved_cases"]),
        ("Executed", c["executed"]),
        ("Passed", c["passed"]),
        ("Failed", c["failed"]),
        ("Blocked", c["blocked"]),
        ("Skipped", c["skipped"]),
        ("Pass Rate", f"{c['pass_rate']}%"),
    )
    kpi_html = '<div class="kpi-grid">' + "".join(
        f'<div class="kpi-card"><div class="kpi-label">{_esc(k)}</div>'
        f'<div class="kpi-value">{_esc(v)}</div></div>'
        for k, v in kpis
    ) + "</div>"

    bullets_html = "".join(f"<li>{_esc(b)}</li>" for b in report.get("executive_summary", []))
    exec_html = (
        f"<ul>{bullets_html}</ul>"
        f"<p><strong>Release Recommendation:</strong> {_esc(report.get('release_recommendation_note', ''))}</p>"
    )

    rtm = report.get("rtm", [])
    if rtm:
        rtm_rows = "".join(
            "<tr>"
            f"<td>{_esc(r['req_id'])}</td>"
            f"<td>{_esc(r['title'])}</td>"
            f"<td>{_esc(', '.join(r.get('test_ids', [])) or '-')}</td>"
            f"<td>{_status_badge(str(r['status']))}</td>"
            "</tr>"
            for r in rtm
        )
        rtm_html = (
            "<table><thead><tr><th>Req ID</th><th>Requirement Title</th>"
            f"<th>Linked Test Cases</th><th>Status</th></tr></thead><tbody>{rtm_rows}</tbody></table>"
        )
    else:
        rtm_html = '<p class="muted">No requirements recorded for this run.</p>'

    defects = report.get("defects", [])
    if defects:
        def_cards = []
        for d in defects:
            steps_li = "".join(f"<li>{_esc(s)}</li>" for s in d.get("repro_steps", []))
            errs = d.get("console_errors") or []
            err_html = (
                "<p><strong>Console Errors:</strong> "
                + ", ".join(f"<code>{_esc(e)}</code>" for e in errs)
                + "</p>"
                if errs
                else ""
            )
            def_cards.append(
                '<div class="card">'
                f"<h3>{_esc(d.get('test_id'))}: {_esc(d.get('title'))} ({_esc(str(d.get('severity', '')).upper())})</h3>"
                f"<p><strong>Evidence:</strong> {_esc(d.get('evidence_summary'))}</p>"
                f"{err_html}"
                f"<p><strong>Steps to Reproduce:</strong></p><ol>{steps_li}</ol>"
                "</div>"
            )
        defects_html = "".join(def_cards)
    else:
        defects_html = '<p class="muted">No defects detected.</p>'

    gaps = report.get("coverage_gaps", [])
    if gaps:
        gap_rows = "".join(
            f"<tr><td>{_esc(g.get('test_id'))}</td><td>{_esc(g.get('title'))}</td>"
            f"<td>{_esc(str(g.get('severity', '')).upper())}</td><td>{_esc(g.get('reason'))}</td></tr>"
            for g in gaps
        )
        gaps_html = (
            "<table><thead><tr><th>Item ID</th><th>Title</th><th>Severity</th><th>Reason</th></tr></thead>"
            f"<tbody>{gap_rows}</tbody></table>"
        )
    else:
        gaps_html = '<p class="muted">No coverage gaps identified.</p>'

    spec_notes = run.get("spec_notes", [])
    if spec_notes:
        note_rows = "".join(
            f"<tr><td>{_esc(n.get('kind'))}</td><td>{_esc(n.get('label'))}</td>"
            f"<td>{_esc(n.get('detail'))}</td></tr>"
            for n in spec_notes
        )
        notes_html = (
            "<table><thead><tr><th>Kind</th><th>Assumption / Note</th><th>Detail</th></tr></thead>"
            f"<tbody>{note_rows}</tbody></table>"
        )
    else:
        notes_html = '<p class="muted">No BA assumptions or spec notes recorded.</p>'

    approval_rows = "".join(
        f"<tr><td><strong>{_esc(role)}</strong></td><td>&nbsp;</td><td>&nbsp;</td><td style='height:26px'>&nbsp;</td></tr>"
        for role in _APPROVAL_ROLES
    )
    approval_html = (
        "<table><thead><tr><th>Role</th><th>Name</th>"
        "<th>Decision (Approve / Conditional / Reject)</th><th>Signature &amp; Date</th></tr></thead>"
        f"<tbody>{approval_rows}</tbody></table>"
    )

    html_doc = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<style>{_BASE_PRINT_CSS}</style></head><body>"
        f"<h1>SIT Sign-Off Summary: {_esc(title_text)}</h1>"
        f"{meta_html}{verdict_html}"
        f"<h2>KPI Summary</h2>{kpi_html}"
        f"<h2>Executive Summary &amp; Release Recommendation</h2>{exec_html}"
        f"<h2>Requirement Traceability Matrix</h2>{rtm_html}"
        f"<h2>Defect Log</h2>{defects_html}"
        f"<h2>Coverage Gaps &amp; BA Assumptions</h2>{gaps_html}{notes_html}"
        f"<h2>Formal Sign-Off Approval</h2>{approval_html}"
        "</body></html>"
    )
    return await _html_to_pdf(html_doc)


# ---------------------------------------------------------------- Screenshot Evidence (.docx / .pdf)


def render_evidence_docx(
    run: dict[str, Any],
    *,
    artifacts_dir: Path,
    screenshot_mode: Literal["all", "key"] = "all",
    project_name: str = "",
    project_no: str = "",
    created_by: str = "",
) -> bytes:
    """Render per-case execution trajectories and embedded screenshots as `.docx` bytes."""
    doc = Document()
    _configure_doc(doc)

    facts = run.get("signoff") or compute_signoff_facts(run)
    groups = group_test_cases_by_requirement(run)
    run_id = str(run.get("id", ""))

    title_text = project_name.strip() or str(run.get("title") or run_id or "SIT Run")
    heading = doc.add_heading(f"SIT Result & Screenshot Evidence: {title_text}", level=0)
    heading.runs[0].font.color.rgb = RGBColor(0x11, 0x18, 0x27)

    meta = _meta_fields(
        run,
        project_name=project_name,
        project_no=project_no,
        created_by=created_by,
    )
    meta.append(
        ("Screenshot Mode", "All Steps" if screenshot_mode == "all" else "Key / Final Only")
    )
    _add_metadata_table(doc, meta)

    doc.add_heading("Execution Summary & RTM Index", level=1)
    c = facts["counts"]
    _add_styled_table(
        doc,
        ("Total", "Approved", "Executed", "Passed", "Failed", "Blocked", "Skipped", "Pass Rate"),
        [
            (
                str(c["total_cases"]),
                str(c["approved_cases"]),
                str(c["executed"]),
                str(c["passed"]),
                str(c["failed"]),
                str(c["blocked"]),
                str(c["skipped"]),
                f"{c['pass_rate']}%",
            )
        ],
        header_fill="CFE2F3",
    )

    if facts.get("rtm"):
        doc.add_paragraph()
        _add_styled_table(
            doc,
            ("Req ID", "Requirement Title", "Linked Tests", "Status"),
            [
                (
                    str(r["req_id"]),
                    str(r["title"]),
                    ", ".join(r.get("test_ids", [])) or "-",
                    str(r["status"]),
                )
                for r in facts["rtm"]
            ],
            header_fill="E5E7EB",
            status_col=3,
        )

    for grp in groups:
        doc.add_heading(f"{grp['req_no']}: {grp['title']} ({grp['priority_label']})", level=1)
        if not grp["cases"]:
            doc.add_paragraph("No test cases linked to this requirement.")
            continue

        for item in grp["cases"]:
            tc = item["tc"]
            ex = item["execution"]
            doc.add_heading(
                f"{item['exported_tc_id']} ({tc.get('test_id', '')}) — {tc.get('title', '')}",
                level=2,
            )
            detail_rows = [
                ("Status", item["status"]),
                ("Priority / Dimension", f"{item['priority_label']} ({item['type']})"),
                ("Persona", str(tc.get("persona", ""))),
                ("Preconditions", item["precondition"] or "-"),
                ("Navigation Goal", str(tc.get("navigation_goal", ""))),
                ("Expected Assertion", item["expected_result"]),
                (
                    "Execution Evidence",
                    str(ex.get("evidence_summary", "")) if ex else "Not executed.",
                ),
            ]
            _add_metadata_table(doc, detail_rows)

            if ex and ex.get("trajectory"):
                doc.add_paragraph()
                traj_rows = [
                    (
                        str(step.get("step", "")),
                        str(step.get("action", "")),
                        str(step.get("target") or "-"),
                        str(step.get("thought") or ""),
                        str(step.get("outcome") or ""),
                        str(step.get("url") or ""),
                    )
                    for step in ex["trajectory"]
                ]
                _add_styled_table(
                    doc,
                    ("Step", "Action", "Target", "Thought", "Outcome", "URL"),
                    traj_rows,
                    header_fill="E5E7EB",
                )

            api_results = ex.get("api_check_results") if ex else None
            if api_results:
                doc.add_paragraph()
                p_api = doc.add_paragraph()
                r_api = p_api.add_run("API Assertions")
                r_api.bold = True
                r_api.font.size = Pt(10)
                api_rows = []
                for chk in api_results:
                    actual_txt = str(chk.get("actual_summary") or "-")
                    err_txt = str(chk.get("error") or "").strip()
                    if err_txt and err_txt not in actual_txt:
                        actual_txt = f"{actual_txt} ({err_txt})" if actual_txt != "-" else err_txt
                    api_rows.append(
                        (
                            str(chk.get("label") or chk.get("check_id") or ""),
                            "PASS" if chk.get("passed") else "FAIL",
                            _format_matched_api_call(chk),
                            str(chk.get("expected_summary") or "-"),
                            actual_txt,
                        )
                    )
                _add_styled_table(
                    doc,
                    ("Label", "Status", "Matched Call", "Expected", "Actual"),
                    api_rows,
                    header_fill="CFE2F3",
                    status_col=1,
                )

            notable_logs = _select_notable_api_logs(list(ex.get("api_logs") or [])) if ex else []
            if notable_logs:
                doc.add_paragraph()
                p_logs = doc.add_paragraph()
                r_logs = p_logs.add_run("API Logs")
                r_logs.bold = True
                r_logs.font.size = Pt(10)
                log_rows = [
                    (
                        str(log.get("step_number")) if log.get("step_number") else "-",
                        str(log.get("method") or "GET").upper(),
                        str(log.get("path") or "/"),
                        str(log.get("status", "")),
                        _format_api_latency(log.get("duration_ms")),
                        _truncate_api_excerpt(log.get("response_excerpt"), 200),
                    )
                    for log in notable_logs
                ]
                _add_styled_table(
                    doc,
                    ("Step", "Method", "Path", "Status", "Latency", "Response Excerpt"),
                    log_rows,
                    header_fill="E5E7EB",
                )

            db_results = ex.get("db_check_results") if ex else None
            if db_results:
                doc.add_paragraph()
                p_db = doc.add_paragraph()
                r_db = p_db.add_run("Database Verification")
                r_db.bold = True
                r_db.font.size = Pt(10)
                db_rows = [
                    (
                        str(chk.get("label") or chk.get("check_id") or ""),
                        "PASS" if chk.get("passed") else "FAIL",
                        str(chk.get("row_count", 0)),
                        str(chk.get("expected_summary") or "-"),
                        str(chk.get("error") or chk.get("actual_summary") or "-"),
                        _format_db_sample_rows(chk.get("sample_rows") or []),
                    )
                    for chk in db_results
                ]
                _add_styled_table(
                    doc,
                    ("Label", "Status", "Rows", "Expected", "Actual / Error", "Sample Data"),
                    db_rows,
                    header_fill="CFE2F3",
                    status_col=1,
                )

            if ex:
                shots = _select_screenshots(ex, screenshot_mode)
                for caption, rel_path in shots:
                    resolved = _resolve_screenshot(artifacts_dir, run_id, rel_path)
                    if resolved is None:
                        p = doc.add_paragraph()
                        p.add_run(f"[Screenshot unavailable: {rel_path}]").italic = True
                        continue
                    try:
                        png_bytes = _webp_or_image_to_png_bytes(resolved)
                        p_img = doc.add_paragraph()
                        p_img.add_run().add_picture(io.BytesIO(png_bytes), width=Inches(6.0))
                        p_cap = doc.add_paragraph()
                        cap_run = p_cap.add_run(caption)
                        cap_run.italic = True
                        cap_run.font.size = Pt(8.5)
                    except OSError:
                        p = doc.add_paragraph()
                        p.add_run(f"[Screenshot unreadable: {rel_path}]").italic = True

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


async def render_evidence_pdf(
    run: dict[str, Any],
    *,
    artifacts_dir: Path,
    screenshot_mode: Literal["all", "key"] = "all",
    project_name: str = "",
    project_no: str = "",
    created_by: str = "",
) -> bytes:
    """Render per-case execution trajectories and base64 screenshots as PDF bytes."""
    facts = run.get("signoff") or compute_signoff_facts(run)
    groups = group_test_cases_by_requirement(run)
    run_id = str(run.get("id", ""))
    title_text = project_name.strip() or str(run.get("title") or run_id or "SIT Run")

    meta = _meta_fields(
        run,
        project_name=project_name,
        project_no=project_no,
        created_by=created_by,
    )
    meta.append(
        ("Screenshot Mode", "All Steps" if screenshot_mode == "all" else "Key / Final Only")
    )
    meta_html = _meta_html(meta)

    c = facts["counts"]
    kpis = (
        ("Total Cases", c["total_cases"]),
        ("Approved", c["approved_cases"]),
        ("Executed", c["executed"]),
        ("Passed", c["passed"]),
        ("Failed", c["failed"]),
        ("Blocked", c["blocked"]),
        ("Skipped", c["skipped"]),
        ("Pass Rate", f"{c['pass_rate']}%"),
    )
    kpi_html = '<div class="kpi-grid">' + "".join(
        f'<div class="kpi-card"><div class="kpi-label">{_esc(k)}</div>'
        f'<div class="kpi-value">{_esc(v)}</div></div>'
        for k, v in kpis
    ) + "</div>"

    rtm = facts.get("rtm", [])
    if rtm:
        rtm_rows = "".join(
            f"<tr><td>{_esc(r['req_id'])}</td><td>{_esc(r['title'])}</td>"
            f"<td>{_esc(', '.join(r.get('test_ids', [])) or '-')}</td>"
            f"<td>{_status_badge(str(r['status']))}</td></tr>"
            for r in rtm
        )
        rtm_html = (
            "<table><thead><tr><th>Req ID</th><th>Requirement Title</th>"
            f"<th>Linked Tests</th><th>Status</th></tr></thead><tbody>{rtm_rows}</tbody></table>"
        )
    else:
        rtm_html = ""

    sections_html: list[str] = []
    for grp in groups:
        sections_html.append(
            f"<h2>{_esc(grp['req_no'])}: {_esc(grp['title'])} ({_esc(grp['priority_label'])})</h2>"
        )
        if not grp["cases"]:
            sections_html.append('<p class="muted">No test cases linked to this requirement.</p>')
            continue

        for item in grp["cases"]:
            tc = item["tc"]
            ex = item["execution"]
            evidence_text = str(ex.get("evidence_summary", "")) if ex else "Not executed."
            traj_html = ""
            if ex and ex.get("trajectory"):
                t_rows = "".join(
                    "<tr>"
                    f"<td>{_esc(s.get('step', ''))}</td>"
                    f"<td>{_esc(s.get('action', ''))}</td>"
                    f"<td>{_esc(s.get('target') or '-')}</td>"
                    f"<td>{_esc(s.get('thought') or '')}</td>"
                    f"<td>{_esc(s.get('outcome') or '')}</td>"
                    "</tr>"
                    for s in ex["trajectory"]
                )
                traj_html = (
                    "<table><thead><tr><th>Step</th><th>Action</th><th>Target</th>"
                    f"<th>Thought</th><th>Outcome</th></tr></thead><tbody>{t_rows}</tbody></table>"
                )

            api_checks_html = ""
            if ex and ex.get("api_check_results"):
                a_rows = []
                for chk in ex["api_check_results"]:
                    actual_txt = str(chk.get("actual_summary") or "-")
                    err_txt = str(chk.get("error") or "").strip()
                    if err_txt and err_txt not in actual_txt:
                        actual_txt = f"{actual_txt} ({err_txt})" if actual_txt != "-" else err_txt
                    a_rows.append(
                        "<tr>"
                        f"<td>{_esc(chk.get('label') or chk.get('check_id') or '')}</td>"
                        f"<td>{_status_badge('PASS' if chk.get('passed') else 'FAIL')}</td>"
                        f"<td>{_esc(_format_matched_api_call(chk))}</td>"
                        f"<td>{_esc(chk.get('expected_summary') or '-')}</td>"
                        f"<td>{_esc(actual_txt)}</td>"
                        "</tr>"
                    )
                api_checks_html = (
                    "<h3>API Assertions</h3>"
                    "<table><thead><tr><th>Label</th><th>Status</th><th>Matched Call</th>"
                    "<th>Expected</th><th>Actual</th>"
                    f"</tr></thead><tbody>{''.join(a_rows)}</tbody></table>"
                )

            api_logs_html = ""
            notable_logs = _select_notable_api_logs(list(ex.get("api_logs") or [])) if ex else []
            if notable_logs:
                l_rows = "".join(
                    "<tr>"
                    f"<td>{_esc(log.get('step_number') if log.get('step_number') else '-')}</td>"
                    f"<td>{_esc(str(log.get('method') or 'GET').upper())}</td>"
                    f"<td>{_esc(log.get('path') or '/')}</td>"
                    f"<td>{_esc(log.get('status', ''))}</td>"
                    f"<td>{_esc(_format_api_latency(log.get('duration_ms')))}</td>"
                    f"<td>{_esc(_truncate_api_excerpt(log.get('response_excerpt'), 200))}</td>"
                    "</tr>"
                    for log in notable_logs
                )
                api_logs_html = (
                    "<h3>API Logs</h3>"
                    "<table><thead><tr><th>Step</th><th>Method</th><th>Path</th>"
                    "<th>Status</th><th>Latency</th><th>Response Excerpt</th>"
                    f"</tr></thead><tbody>{l_rows}</tbody></table>"
                )

            db_html = ""
            if ex and ex.get("db_check_results"):
                d_rows = "".join(
                    "<tr>"
                    f"<td>{_esc(chk.get('label') or chk.get('check_id') or '')}</td>"
                    f"<td>{_status_badge('PASS' if chk.get('passed') else 'FAIL')}</td>"
                    f"<td>{_esc(chk.get('row_count', 0))}</td>"
                    f"<td>{_esc(chk.get('expected_summary') or '-')}</td>"
                    f"<td>{_esc(chk.get('error') or chk.get('actual_summary') or '-')}</td>"
                    f"<td>{_esc(_format_db_sample_rows(chk.get('sample_rows') or []))}</td>"
                    "</tr>"
                    for chk in ex["db_check_results"]
                )
                db_html = (
                    "<h3>Database Verification</h3>"
                    "<table><thead><tr><th>Label</th><th>Status</th><th>Rows</th>"
                    "<th>Expected</th><th>Actual / Error</th><th>Sample Data</th>"
                    f"</tr></thead><tbody>{d_rows}</tbody></table>"
                )

            shots_html = ""
            if ex:
                shot_blocks: list[str] = []
                for caption, rel_path in _select_screenshots(ex, screenshot_mode):
                    resolved = _resolve_screenshot(artifacts_dir, run_id, rel_path)
                    if resolved is None:
                        shot_blocks.append(
                            f'<p class="muted">[Screenshot unavailable: {_esc(rel_path)}]</p>'
                        )
                        continue
                    mime = _IMAGE_MIME_BY_SUFFIX.get(resolved.suffix.lower(), "image/webp")
                    try:
                        b64 = base64.b64encode(resolved.read_bytes()).decode("ascii")
                        shot_blocks.append(
                            '<div class="shot-box">'
                            f'<img src="data:{mime};base64,{b64}" alt="{_esc(caption)}" />'
                            f'<div class="shot-caption">{_esc(caption)}</div>'
                            "</div>"
                        )
                    except OSError:
                        shot_blocks.append(
                            f'<p class="muted">[Screenshot unreadable: {_esc(rel_path)}]</p>'
                        )
                shots_html = "".join(shot_blocks)

            sections_html.append(
                '<div class="card">'
                f"<h3>{_esc(item['exported_tc_id'])} ({_esc(tc.get('test_id', ''))}) "
                f"— {_esc(tc.get('title', ''))} {_status_badge(item['status'])}</h3>"
                f"<p><strong>Priority:</strong> {_esc(item['priority_label'])} | "
                f"<strong>Dimension:</strong> {_esc(item['type'])} | "
                f"<strong>Persona:</strong> {_esc(tc.get('persona', ''))}</p>"
                f"<p><strong>Preconditions:</strong> {_esc(item['precondition'] or '-')}<br>"
                f"<strong>Goal:</strong> {_esc(tc.get('navigation_goal', ''))}<br>"
                f"<strong>Expected:</strong> {_esc(item['expected_result'])}<br>"
                f"<strong>Evidence:</strong> {_esc(evidence_text)}</p>"
                f"{traj_html}{api_checks_html}{api_logs_html}{db_html}{shots_html}"
                "</div>"
            )

    html_doc = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<style>{_BASE_PRINT_CSS}</style></head><body>"
        f"<h1>SIT Result &amp; Screenshot Evidence: {_esc(title_text)}</h1>"
        f"{meta_html}"
        f"<h2>Execution Summary &amp; RTM Index</h2>{kpi_html}{rtm_html}"
        f"{''.join(sections_html)}"
        "</body></html>"
    )
    return await _html_to_pdf(html_doc)
