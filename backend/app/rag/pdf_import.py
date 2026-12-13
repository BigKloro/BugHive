"""PDF PRD importer using PyMuPDF: heading promotion, table extraction, and req ID detection."""

from __future__ import annotations

import re
import statistics
from pathlib import Path
from typing import Any

import pymupdf
from pydantic import BaseModel

from app.rag.schemas import parse_pasted_spec


class PdfImportError(Exception):
    """Error raised when a PRD PDF cannot be validated or extracted."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


class PdfExtractResult(BaseModel):
    """Structured result of extracting a PRD PDF into Markdown."""

    title: str
    filename: str
    page_count: int
    image_count: int
    char_count: int
    markdown: str
    detected_req_ids: list[str]
    warnings: list[str]


def _format_table_markdown(rows: list[list[Any]]) -> str:
    cleaned_rows: list[list[str]] = []
    for row in rows:
        cells = [
            re.sub(r"\s+", " ", str(cell or "")).strip().replace("|", "\\|")
            for cell in row
        ]
        if any(cells):
            cleaned_rows.append(cells)
    if not cleaned_rows:
        return ""
    col_count = max(len(r) for r in cleaned_rows)
    padded = [r + [""] * (col_count - len(r)) for r in cleaned_rows]
    non_empty_cols = [c for c in range(col_count) if any(r[c] for r in padded)]
    if not non_empty_cols:
        return ""
    trimmed = [[r[c] for c in non_empty_cols] for r in padded]
    lines = [
        "| " + " | ".join(trimmed[0]) + " |",
        "| " + " | ".join(["---"] * len(non_empty_cols)) + " |",
    ]
    for r in trimmed[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _overlaps_table(bbox: tuple[float, float, float, float], table_rects: list[pymupdf.Rect]) -> bool:
    if not table_rects:
        return False
    rect = pymupdf.Rect(bbox)
    area = max(rect.get_area(), 1e-6)
    for t_rect in table_rects:
        inter = rect & t_rect
        if not inter.is_empty and (inter.get_area() / area) >= 0.35:
            return True
    return False


def _line_text_and_style(line: dict[str, Any]) -> tuple[str, float, bool]:
    parts: list[str] = []
    weighted_sizes: list[tuple[float, int]] = []
    bold_chars = 0
    total_chars = 0
    for span in line.get("spans") or []:
        text = str(span.get("text") or "")
        if not text:
            continue
        parts.append(text)
        stripped_len = len(text.strip())
        if stripped_len > 0:
            size = float(span.get("size") or 0.0)
            weighted_sizes.append((size, stripped_len))
            flags = int(span.get("flags") or 0)
            font_name = str(span.get("font") or "").lower()
            is_span_bold = bool(flags & 16) or "bold" in font_name or "black" in font_name
            if is_span_bold:
                bold_chars += stripped_len
            total_chars += stripped_len
    joined = re.sub(r"\s+", " ", "".join(parts)).strip()
    if not weighted_sizes:
        return joined, 0.0, False
    dominant_size = max(weighted_sizes, key=lambda item: item[1])[0]
    is_bold = total_chars > 0 and (bold_chars / total_chars) >= 0.6
    return joined, dominant_size, is_bold


def extract_prd_pdf(
    pdf_bytes: bytes,
    *,
    filename: str = "prd.pdf",
    max_pages: int = 80,
    max_bytes: int = 20 * 1024 * 1024,
) -> PdfExtractResult:
    """Extract structured Markdown, tables, and detected requirement IDs from a PRD PDF."""
    if not pdf_bytes:
        raise PdfImportError(400, "Uploaded PDF file is empty.")
    if len(pdf_bytes) > max_bytes:
        raise PdfImportError(
            400,
            f"PDF exceeds the maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
        )
    if b"%PDF-" not in pdf_bytes[:1024]:
        raise PdfImportError(400, "File does not appear to be a valid PDF document.")

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise PdfImportError(400, f"Could not read PDF file: {exc}") from exc

    try:
        if doc.is_encrypted or doc.needs_pass:
            raise PdfImportError(400, "Encrypted or password-protected PDFs are not supported.")

        total_pages = len(doc)
        if total_pages == 0:
            raise PdfImportError(400, "PDF contains no pages.")

        pages_to_read = min(total_pages, max_pages)
        warnings: list[str] = []
        if total_pages > max_pages:
            warnings.append(
                f"PDF has {total_pages} pages; only the first {max_pages} pages were imported."
            )

        page_tables: list[list[tuple[float, pymupdf.Rect, str]]] = []
        page_dicts: list[dict[str, Any]] = []
        font_sizes: list[float] = []
        image_count = 0

        for idx in range(pages_to_read):
            page = doc[idx]
            image_count += len(page.get_images(full=False))

            tables_on_page: list[tuple[float, pymupdf.Rect, str]] = []
            try:
                finder = page.find_tables()
                for tbl in finder.tables:
                    md_table = _format_table_markdown(tbl.extract())
                    if md_table:
                        t_rect = pymupdf.Rect(tbl.bbox)
                        tables_on_page.append((float(tbl.bbox[1]), t_rect, md_table))
            except Exception:  # noqa: BLE001
                tables_on_page = []
            page_tables.append(tables_on_page)

            table_rects = [item[1] for item in tables_on_page]
            text_dict = page.get_text("dict")
            page_dicts.append(text_dict)

            for block in text_dict.get("blocks") or []:
                if block.get("type") != 0:
                    continue
                if _overlaps_table(tuple(block["bbox"]), table_rects):
                    continue
                for line in block.get("lines") or []:
                    if _overlaps_table(tuple(line["bbox"]), table_rects):
                        continue
                    for span in line.get("spans") or []:
                        text = str(span.get("text") or "").strip()
                        size = float(span.get("size") or 0.0)
                        if text and size > 0:
                            weight = max(1, min(len(text), 200))
                            font_sizes.extend([round(size, 1)] * weight)

        body_size = statistics.median(font_sizes) if font_sizes else 11.0
        markdown_items: list[str] = []

        for idx in range(pages_to_read):
            tables_on_page = page_tables[idx]
            table_rects = [item[1] for item in tables_on_page]
            positioned_segments: list[tuple[float, float, str]] = [
                (y0, rect.x0, md_table) for y0, rect, md_table in tables_on_page
            ]

            for block in page_dicts[idx].get("blocks") or []:
                if block.get("type") != 0:
                    continue
                if _overlaps_table(tuple(block["bbox"]), table_rects):
                    continue

                block_lines: list[tuple[str, float, bool, tuple[float, float, float, float]]] = []
                for line in block.get("lines") or []:
                    if _overlaps_table(tuple(line["bbox"]), table_rects):
                        continue
                    text, size, is_bold = _line_text_and_style(line)
                    if text:
                        block_lines.append((text, size, is_bold, tuple(line["bbox"])))

                if not block_lines:
                    continue

                paragraph_lines: list[str] = []
                para_bbox: tuple[float, float, float, float] | None = None
                for text, size, is_bold, l_bbox in block_lines:
                    is_heading = (
                        len(text) <= 120
                        and not text.startswith(("-", "*", "#"))
                        and (
                            size >= body_size * 1.45
                            or size >= body_size * 1.15
                            or (is_bold and size >= body_size * 1.08)
                        )
                    )
                    if is_heading:
                        if paragraph_lines and para_bbox is not None:
                            positioned_segments.append(
                                (para_bbox[1], para_bbox[0], " ".join(paragraph_lines))
                            )
                            paragraph_lines = []
                            para_bbox = None
                        prefix = "#" if size >= body_size * 1.45 else "##"
                        positioned_segments.append((l_bbox[1], l_bbox[0], f"{prefix} {text}"))
                    else:
                        if para_bbox is None:
                            para_bbox = l_bbox
                        paragraph_lines.append(text)
                if paragraph_lines and para_bbox is not None:
                    positioned_segments.append(
                        (para_bbox[1], para_bbox[0], " ".join(paragraph_lines))
                    )

            positioned_segments.sort(key=lambda seg: (round(seg[0], 1), seg[1]))
            markdown_items.extend(seg[2] for seg in positioned_segments if seg[2].strip())

        markdown = re.sub(r"\n{3,}", "\n\n", "\n\n".join(markdown_items)).strip()
        char_count = len(markdown)
        detected_req_ids = [r.req_id for r in parse_pasted_spec(markdown)]

        title = ""
        for line in markdown.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                title = stripped.lstrip("#").strip()
                break
        if not title:
            title = str((doc.metadata or {}).get("title") or "").strip()
        if not title:
            title = Path(filename).stem or "Imported PRD"

        if char_count < 50:
            warnings.append(
                "Extracted text is very short (< 50 characters). This PDF may be scanned or image-only."
            )
        if image_count > 0:
            warnings.append(
                f"Detected {image_count} embedded image(s); visual diagrams/screenshots are not extracted as text."
            )
        if char_count > 20_000:
            warnings.append(
                f"Large PRD ({char_count:,} characters); consider indexing it into the Knowledge Base and enabling RAG."
            )

        return PdfExtractResult(
            title=title,
            filename=filename,
            page_count=total_pages,
            image_count=image_count,
            char_count=char_count,
            markdown=markdown,
            detected_req_ids=detected_req_ids,
            warnings=warnings,
        )
    finally:
        doc.close()
