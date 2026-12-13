"""Offline tests for PyMuPDF PRD extraction using synthetic generated PDFs."""

from __future__ import annotations

import io

import pymupdf
import pytest
from PIL import Image

from app.rag.pdf_import import PdfImportError, extract_prd_pdf


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), "navy").save(buf, format="PNG")
    return buf.getvalue()


def _build_synthetic_prd_pdf(*, with_image: bool = True, with_table: bool = True) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 70), "SwagLabs PRD", fontsize=22, fontname="helv")
    page.insert_text((50, 110), "REQ-LOGIN-01 User Sign In", fontsize=15, fontname="hebo")
    page.insert_text(
        (50, 135),
        "Registered users authenticate with username and password to open the inventory.",
        fontsize=11,
        fontname="helv",
    )
    page.insert_text((50, 165), "DEMO-101 Cart Badge", fontsize=15, fontname="hebo")
    page.insert_text(
        (50, 190),
        "Adding an item increments the cart badge count immediately.",
        fontsize=11,
        fontname="helv",
    )

    if with_table:
        # Draw a clean 2x2 grid table so PyMuPDF find_tables() detects it.
        x0, x1, x2 = 50, 220, 450
        y0, y1, y2 = 230, 260, 290
        for x in (x0, x1, x2):
            page.draw_line((x, y0), (x, y2))
        for y in (y0, y1, y2):
            page.draw_line((x0, y), (x2, y))
        page.insert_text((60, 250), "Role", fontsize=11, fontname="hebo")
        page.insert_text((230, 250), "Expected View", fontsize=11, fontname="hebo")
        page.insert_text((60, 280), "standard_user", fontsize=11, fontname="helv")
        page.insert_text((230, 280), "Product catalog", fontsize=11, fontname="helv")

    if with_image:
        page.insert_image(pymupdf.Rect(50, 320, 110, 380), stream=_png_bytes())

    data = doc.tobytes()
    doc.close()
    return data


def test_extract_prd_pdf_headings_tables_images_and_req_ids() -> None:
    pdf_bytes = _build_synthetic_prd_pdf(with_image=True, with_table=True)
    res = extract_prd_pdf(pdf_bytes, filename="swaglabs_prd.pdf")

    assert res.title == "SwagLabs PRD"
    assert res.filename == "swaglabs_prd.pdf"
    assert res.page_count == 1
    assert res.image_count == 1
    assert res.char_count == len(res.markdown)
    assert "# SwagLabs PRD" in res.markdown
    assert "## REQ-LOGIN-01 User Sign In" in res.markdown
    assert "## DEMO-101 Cart Badge" in res.markdown
    assert "| Role | Expected View |" in res.markdown
    assert "| standard_user | Product catalog |" in res.markdown
    assert res.markdown.count("Expected View") == 1  # table text is not duplicated
    assert "REQ-LOGIN-01" in res.detected_req_ids
    assert "DEMO-101" in res.detected_req_ids
    assert any("image" in w.lower() for w in res.warnings)


def test_extract_prd_pdf_warnings_for_scanned_page_cap_and_large_text() -> None:
    # Scanned / empty-text PDF
    empty_doc = pymupdf.open()
    p = empty_doc.new_page()
    p.insert_image(pymupdf.Rect(20, 20, 120, 120), stream=_png_bytes())
    scanned_bytes = empty_doc.tobytes()
    empty_doc.close()

    scanned = extract_prd_pdf(scanned_bytes, filename="scanned.pdf")
    assert scanned.char_count < 50
    assert any("scanned" in w.lower() or "short" in w.lower() for w in scanned.warnings)
    assert any("image" in w.lower() for w in scanned.warnings)

    # Page cap + large character count (> 20,000 chars)
    big_doc = pymupdf.open()
    paragraph = "Requirement acceptance criteria details for SwagLabs checkout workflow. " * 25
    for idx in range(15):
        pg = big_doc.new_page()
        pg.insert_text((40, 50), f"REQ-PAGE-{idx + 1:02d} Section", fontsize=15, fontname="hebo")
        y = 80
        for line_idx in range(25):
            pg.insert_text((40, y), f"{line_idx}: {paragraph[:95]}", fontsize=10, fontname="helv")
            y += 14
    big_bytes = big_doc.tobytes()
    big_doc.close()

    capped = extract_prd_pdf(big_bytes, filename="big.pdf", max_pages=12)
    assert capped.page_count == 15
    assert capped.char_count > 20_000
    assert any("12 pages" in w for w in capped.warnings)
    assert any("knowledge base" in w.lower() or "rag" in w.lower() for w in capped.warnings)


def test_extract_prd_pdf_rejects_invalid_oversized_corrupt_and_encrypted() -> None:
    with pytest.raises(PdfImportError) as empty_exc:
        extract_prd_pdf(b"")
    assert empty_exc.value.status_code == 400

    with pytest.raises(PdfImportError) as non_pdf_exc:
        extract_prd_pdf(b"not a pdf file at all")
    assert non_pdf_exc.value.status_code == 400

    with pytest.raises(PdfImportError) as size_exc:
        extract_prd_pdf(b"%PDF-1.4\nhello", max_bytes=5)
    assert size_exc.value.status_code == 400

    with pytest.raises(PdfImportError) as corrupt_exc:
        extract_prd_pdf(b"%PDF-1.4\ncorrupt-payload-without-trailer")
    assert corrupt_exc.value.status_code == 400

    enc_doc = pymupdf.open()
    enc_page = enc_doc.new_page()
    enc_page.insert_text((50, 50), "Confidential")
    enc_bytes = enc_doc.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="secret",
        owner_pw="owner",
    )
    enc_doc.close()

    with pytest.raises(PdfImportError) as enc_exc:
        extract_prd_pdf(enc_bytes)
    assert enc_exc.value.status_code == 400
    assert "encrypt" in enc_exc.value.message.lower()
