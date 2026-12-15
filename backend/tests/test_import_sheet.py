"""Offline unit tests for spreadsheet (.xlsx/.xlsm/.csv) test case import and templates."""

from __future__ import annotations

import io
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook

from app.signoff.export_sheet import export_csv, export_xlsx
from app.signoff.import_sheet import (
    MAX_FILE_BYTES,
    MAX_PARSED_CASES,
    SheetImportError,
    build_import_template_xlsx,
    parse_spreadsheet,
)


def _synthetic_run(*, with_executions: bool = False) -> dict[str, Any]:
    cases = [
        {
            "id": "tc_1",
            "test_id": "HP-01",
            "dimension": "happy_path",
            "title": "Standard user logs in successfully",
            "severity": "critical",
            "persona": "standard_user",
            "preconditions": "User is on the SwagLabs login page.",
            "navigation_goal": "Enter standard_user credentials and click Login.",
            "expected_observable_assertion": "Inventory page is displayed.",
            "source_req_ids": ["REQ-LOGIN-01"],
            "approved": True,
            "review_note": "",
        },
        {
            "id": "tc_2",
            "test_id": "NEG-01",
            "dimension": "negative_auth",
            "title": "Locked out user is rejected",
            "severity": "medium",
            "persona": "locked_out_user",
            "preconditions": "",
            "navigation_goal": "Attempt login with locked_out_user.",
            "expected_observable_assertion": "Locked out error banner appears.",
            "source_req_ids": ["REQ-LOGIN-01", "REQ-SEC-01"],
            "approved": True,
            "review_note": "Verify banner text.",
        },
        {
            "id": "tc_3",
            "test_id": "EDGE-01",
            "dimension": "edge_boundary",
            "title": "Cart badge updates on item add",
            "severity": "high",
            "persona": "standard_user",
            "preconditions": "Logged in.",
            "navigation_goal": "Add one backpack to cart.",
            "expected_observable_assertion": "Cart badge shows 1.",
            "source_req_ids": ["REQ-CART-01"],
            "approved": True,
            "review_note": "",
        },
        {
            "id": "tc_4",
            "test_id": "TC-MAN-01",
            "dimension": "manual",
            "title": "Unapproved optional check",
            "severity": "low",
            "persona": "standard_user",
            "preconditions": "",
            "navigation_goal": "Open menu and check about link.",
            "expected_observable_assertion": "About page loads.",
            "source_req_ids": [],
            "approved": False,
            "review_note": "Out of scope for v1.",
        },
    ]
    executions: list[dict[str, Any]] = []
    if with_executions:
        executions = [
            {
                "id": "ex_1",
                "test_case_id": "tc_1",
                "test_id": "HP-01",
                "worker_name": "browser-runner-1",
                "outcome": "test_passed",
                "failure_reason": None,
                "steps_taken": 3,
                "max_steps": 15,
                "duration_ms": 950.0,
                "evidence_summary": "Inventory heading visible after login.",
                "console_errors": [],
                "trajectory": [],
                "final_screenshot_path": None,
                "started_at": "2026-04-01T10:00:00+00:00",
                "completed_at": "2026-04-01T10:00:05+00:00",
            },
            {
                "id": "ex_2",
                "test_case_id": "tc_2",
                "test_id": "NEG-01",
                "worker_name": "browser-runner-2",
                "outcome": "bug_detected",
                "failure_reason": None,
                "steps_taken": 2,
                "max_steps": 15,
                "duration_ms": 1100.0,
                "evidence_summary": "Missing locked out message.",
                "console_errors": [],
                "trajectory": [],
                "final_screenshot_path": None,
                "started_at": "2026-04-01T10:01:00+00:00",
                "completed_at": "2026-04-01T10:01:04+00:00",
            },
        ]
    return {
        "id": "sit_demo_101",
        "title": "SwagLabs Checkout SIT",
        "target_url": "https://example.test/",
        "requirements": [
            {
                "req_id": "REQ-LOGIN-01",
                "title": "Authentication",
                "source": "pasted",
                "excerpt": "...",
            },
            {
                "req_id": "REQ-CART-01",
                "title": "Shopping Cart",
                "source": "pasted",
                "excerpt": "...",
            },
        ],
        "spec_notes": [],
        "test_cases": cases,
        "executions": executions,
        "signoff": None,
    }


def _wb_bytes(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_bughive_export_xlsx_roundtrip() -> None:
    raw = export_xlsx(_synthetic_run(with_executions=False), project_no="DEMO-101")
    result = parse_spreadsheet(raw, filename="sit_demo_101.xlsx")

    assert result.source_type == "excel"
    assert result.source_name == "sit_demo_101.xlsx"
    assert result.available_sheets == ["RTM", "Test Script", "Defect List", "Note"]
    assert result.selected_sheet == "Test Script"
    assert result.header_row == 1
    assert result.warnings == []

    assert set(result.column_mapping.keys()) == {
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
    }
    assert result.column_mapping["test_id"] == "TC ID"
    assert result.column_mapping["title"] == "Title / Description"
    assert result.column_mapping["severity"] == "Priority"
    assert result.column_mapping["dimension"] == "Type"
    assert result.column_mapping["persona"] is None
    assert result.column_mapping["source_req_ids"] == "Reference"

    assert len(result.test_cases) == 4
    assert result.stats.total_rows == 4
    assert result.stats.valid_count == 4
    assert result.stats.invalid_count == 0
    assert result.stats.approved_count == 3
    assert result.stats.skipped_count == 1

    c1, c2, c3, c4 = result.test_cases
    assert c1.row_number == 3
    assert c1.test_id == "REQ-LOGIN-01-01"
    assert c1.dimension == "happy_path"
    assert c1.severity == "critical"
    assert c1.preconditions == "User is on the SwagLabs login page."
    assert c1.navigation_goal == "Enter standard_user credentials and click Login."
    assert "Precondition:" not in c1.navigation_goal
    assert c1.expected_observable_assertion == "Inventory page is displayed."
    assert c1.source_req_ids == ["REQ-LOGIN-01"]
    assert c1.approved is True
    assert c1.valid is True

    assert c2.test_id == "REQ-LOGIN-01-02"
    assert c2.dimension == "negative_auth"
    assert c2.severity == "medium"
    assert c2.source_req_ids == ["REQ-LOGIN-01", "REQ-SEC-01"]
    assert c2.review_note == "Verify banner text."
    assert c2.approved is True

    assert c3.test_id == "REQ-CART-01-01"
    assert c3.dimension == "edge_boundary"
    assert c3.severity == "high"
    assert c3.navigation_goal == "Add one backpack to cart."
    assert c3.source_req_ids == ["REQ-CART-01"]

    assert c4.test_id == "GEN-01-01"
    assert c4.dimension == "manual"
    assert c4.severity == "low"
    assert c4.source_req_ids == []
    assert c4.approved is False
    assert c4.valid is True

    reqs_by_id = {r.req_id: r for r in result.requirements}
    assert "GEN-01" not in reqs_by_id
    assert reqs_by_id["REQ-LOGIN-01"].title == "Authentication"
    assert reqs_by_id["REQ-LOGIN-01"].source == "pasted"
    assert reqs_by_id["REQ-LOGIN-01"].version == "imported-sheet"
    assert reqs_by_id["REQ-LOGIN-01"].excerpt == "Authentication"
    assert reqs_by_id["REQ-CART-01"].title == "Shopping Cart"
    assert "REQ-SEC-01" in reqs_by_id


def test_bughive_export_csv_roundtrip() -> None:
    csv_text = export_csv(_synthetic_run(with_executions=True))
    result = parse_spreadsheet(csv_text.encode("utf-8"), filename="sit_export.csv")

    assert result.source_type == "csv"
    assert result.available_sheets == ["CSV"]
    assert result.selected_sheet == "CSV"
    assert result.header_row == 1
    assert len(result.test_cases) == 4
    assert [c.test_id for c in result.test_cases] == [
        "REQ-LOGIN-01-01",
        "REQ-LOGIN-01-02",
        "REQ-CART-01-01",
        "GEN-01-01",
    ]
    assert [c.approved for c in result.test_cases] == [True, True, True, False]
    assert (
        result.test_cases[0].navigation_goal
        == "Enter standard_user credentials and click Login."
    )
    assert result.test_cases[1].source_req_ids == ["REQ-LOGIN-01", "REQ-SEC-01"]
    assert result.test_cases[3].source_req_ids == []
    req_ids = [r.req_id for r in result.requirements]
    assert "REQ-LOGIN-01" in req_ids
    assert "REQ-SEC-01" in req_ids
    assert "REQ-CART-01" in req_ids
    assert "GEN-01" not in req_ids


def test_custom_excel_header_at_row_4_and_severity_normalization() -> None:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Checkout Suite"
    ws.merge_cells("A1:G1")
    ws["A1"] = "Project Demo SIT Script"
    ws["A2"] = "Prepared By"
    ws["B2"] = "QA Team"

    ws.append([])  # Row 3 blank
    ws.append(
        ["Test Case ID", "Scenario", "Steps", "Expected Outcome", "Priority", "Persona", "Req ID"]
    )
    ws.append(
        [
            "CHK-01",
            "Place order with card voucher",
            "Open cart and apply synthetic promo code",
            "Discount line appears in order summary",
            "Blocker",
            "vip_buyer",
            "REQ-PROMO-01",
        ]
    )
    ws.append(
        [
            "CHK-02",
            "Clear cart confirmation",
            "Click remove on the single cart item",
            "Cart displays empty state message",
            "Minor",
            "",
            "REQ-CART-02",
        ]
    )

    result = parse_spreadsheet(
        _wb_bytes(wb),
        filename="custom_suite.xlsx",
        default_persona="guest_buyer",
    )
    assert result.header_row == 4
    assert len(result.test_cases) == 2
    assert result.test_cases[0].row_number == 5
    assert result.test_cases[0].severity == "critical"
    assert result.test_cases[0].persona == "vip_buyer"
    assert result.test_cases[0].source_req_ids == ["REQ-PROMO-01"]

    assert result.test_cases[1].row_number == 6
    assert result.test_cases[1].severity == "low"
    assert result.test_cases[1].persona == "guest_buyer"
    assert result.test_cases[1].source_req_ids == ["REQ-CART-02"]


def test_indonesian_headers_and_values() -> None:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Skenario SIT"
    ws.append(
        [
            "Kode TC",
            "Judul",
            "Prasyarat",
            "Langkah Pengujian",
            "Hasil yang Diharapkan",
            "Prioritas",
            "Modul",
            "Pengguna",
            "Catatan",
            "Status",
        ]
    )
    ws.append(
        [
            "ID-01",
            "Pengguna menambahkan produk ke keranjang",
            "Sudah masuk ke halaman katalog",
            "Pilih produk pertama lalu klik Tambah ke Keranjang",
            "Ikon keranjang menampilkan angka 1",
            "Tinggi",
            "Keranjang",
            "pembeli_reguler",
            "Periksa badge di header",
            "Aktif",
        ]
    )
    ws.append(
        [
            "ID-02",
            "Pengguna keluar dari sesi",
            "Sedang berada di halaman utama",
            "Buka menu samping dan pilih Keluar",
            "Pengguna diarahkan kembali ke halaman masuk",
            "Sedang",
            "Auth",
            "",
            "Ditunda untuk rilis berikutnya",
            "Dilewati",
        ]
    )
    ws.append(
        [
            "ID-03",
            "Urutkan katalog berdasarkan harga",
            "",
            "Pilih opsi urutan harga terendah ke tertinggi",
            "Daftar produk tersusun mulai dari harga termurah",
            "Rendah",
            "Fungsional",
            "pembeli_reguler",
            "",
            "",
        ]
    )

    result = parse_spreadsheet(_wb_bytes(wb), filename="skenario_id.xlsx")
    assert result.header_row == 1
    assert result.column_mapping["test_id"] == "Kode TC"
    assert result.column_mapping["title"] == "Judul"
    assert result.column_mapping["preconditions"] == "Prasyarat"
    assert result.column_mapping["navigation_goal"] == "Langkah Pengujian"
    assert result.column_mapping["expected_observable_assertion"] == "Hasil yang Diharapkan"
    assert result.column_mapping["severity"] == "Prioritas"
    assert result.column_mapping["dimension"] == "Modul"
    assert result.column_mapping["persona"] == "Pengguna"
    assert result.column_mapping["review_note"] == "Catatan"

    assert len(result.test_cases) == 3
    assert result.test_cases[0].severity == "high"
    assert result.test_cases[0].dimension == "imported"
    assert result.test_cases[0].persona == "pembeli_reguler"
    assert result.test_cases[0].approved is True

    assert result.test_cases[1].severity == "medium"
    assert result.test_cases[1].dimension == "negative_auth"
    assert result.test_cases[1].approved is False

    assert result.test_cases[2].severity == "low"
    assert result.test_cases[2].dimension == "happy_path"
    assert result.test_cases[2].approved is True


def test_vertical_merged_cells_and_multirow_step_continuation() -> None:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Test Cases"
    ws.append(["Req ID", "Precondition", "TC ID", "Title", "Test Steps", "Expected Result"])

    # Rows 2-3: vertical merge on Req ID & Precondition across two distinct test cases.
    ws.append(
        [
            "REQ-CART-01",
            "User is signed in",
            "TC-01",
            "Add item to cart",
            "Click Add to cart on backpack card",
            "Cart badge displays 1",
        ]
    )
    ws.append(
        [
            None,
            None,
            "TC-02",
            "Remove item from cart",
            "Click Remove on backpack card",
            "Cart badge disappears",
        ]
    )
    ws.merge_cells("A2:A3")
    ws.merge_cells("B2:B3")

    # Row 4: horizontal merged banner section divider (must NOT become a test case).
    ws.append(["-- REQ-CHK-01: Checkout Flow --", None, None, None, None, None])
    ws.merge_cells("A4:F4")

    # Rows 5-6: vertical merge on TC ID, Title, Expected across multi-row steps of 1 case.
    ws.append(
        [
            None,
            "Cart has 1 item",
            "TC-03",
            "Complete checkout",
            "1. Open cart and click Checkout",
            "Order confirmation banner is displayed",
        ]
    )
    ws.append([None, None, None, None, "2. Fill shipping form and submit", None])
    ws.merge_cells("C5:C6")
    ws.merge_cells("D5:D6")
    ws.merge_cells("F5:F6")

    # Rows 7-8: unmerged multi-row continuation appending both steps and expected text.
    ws.append(
        [
            None,
            "",
            "TC-04",
            "Review order summary",
            "1. Navigate to checkout overview",
            "Item subtotal is visible",
        ]
    )
    ws.append(
        [
            None,
            None,
            "",
            "",
            "2. Check tax and total calculation",
            "Total equals subtotal plus tax",
        ]
    )

    result = parse_spreadsheet(_wb_bytes(wb), filename="merged_cases.xlsx")
    assert len(result.test_cases) == 4
    c1, c2, c3, c4 = result.test_cases

    assert c1.source_req_ids == ["REQ-CART-01"]
    assert c2.source_req_ids == ["REQ-CART-01"]
    assert c2.preconditions == "User is signed in"

    assert c3.test_id == "TC-03"
    assert c3.source_req_ids == ["REQ-CHK-01"]
    assert c3.navigation_goal == (
        "1. Open cart and click Checkout\n2. Fill shipping form and submit"
    )
    assert c3.expected_observable_assertion == "Order confirmation banner is displayed"

    assert c4.test_id == "TC-04"
    assert c4.source_req_ids == ["REQ-CHK-01"]
    assert c4.navigation_goal == (
        "1. Navigate to checkout overview\n2. Check tax and total calculation"
    )
    assert c4.expected_observable_assertion == (
        "Item subtotal is visible\nTotal equals subtotal plus tax"
    )


def test_multisheet_selection_and_switching() -> None:
    wb = Workbook()
    ws_cover = wb.active
    assert ws_cover is not None
    ws_cover.title = "Summary"
    ws_cover.append(["Overview", "Release 1.0"])

    ws_uat = wb.create_sheet("UAT")
    ws_uat.append(["TC ID", "Title", "Test Steps", "Expected Result"])
    ws_uat.append(["UAT-1", "UAT login check", "Submit login form", "Home screen opens"])

    ws_extra = wb.create_sheet("Regression")
    ws_extra.append(["TC ID", "Title", "Test Steps", "Expected Result"])
    ws_extra.append(
        ["REG-1", "Regression sort check", "Sort items by price", "Lowest price item first"]
    )
    raw = _wb_bytes(wb)

    default_res = parse_spreadsheet(raw, filename="multi.xlsx")
    assert default_res.available_sheets == ["Summary", "UAT", "Regression"]
    assert default_res.selected_sheet == "UAT"
    assert [c.test_id for c in default_res.test_cases] == ["UAT-1"]

    switched = parse_spreadsheet(raw, filename="multi.xlsx", sheet_name="Regression")
    assert switched.selected_sheet == "Regression"
    assert [c.test_id for c in switched.test_cases] == ["REG-1"]

    with pytest.raises(SheetImportError) as exc_info:
        parse_spreadsheet(raw, filename="multi.xlsx", sheet_name="MissingSheet")
    assert exc_info.value.status_code == 400
    assert "MissingSheet" in exc_info.value.message


def test_smart_sheet_selection_skips_metadata_tabs() -> None:
    wb = Workbook()
    ws_note = wb.active
    assert ws_note is not None
    ws_note.title = "Cover"
    ws_note.append(["Document Title", "QA Plan"])

    ws_cases = wb.create_sheet("Checkout Flow")
    ws_cases.append(["TC ID", "Title", "Test Steps", "Expected Result"])
    ws_cases.append(["C-1", "Verify cart total", "Open cart page", "Subtotal matches item price"])

    result = parse_spreadsheet(_wb_bytes(wb), filename="custom_tabs.xlsx")
    assert result.selected_sheet == "Checkout Flow"
    assert len(result.test_cases) == 1


def test_manual_column_mapping_override_and_unmap() -> None:
    csv_data = (
        b"Alpha,Beta,Gamma,Delta,Epsilon\n"
        b"X-01,Search catalog item,Type backpack in search bar,Matching product card is shown,P1\n"
    )

    result = parse_spreadsheet(
        csv_data,
        filename="opaque_headers.csv",
        column_mapping={
            "test_id": "Alpha",
            "title": "Beta",
            "navigation_goal": "Gamma",
            "expected_observable_assertion": "Delta",
            "severity": "Epsilon",
            "dimension": None,
        },
        source_type="google_drive",
        source_url="https://docs.google.com/spreadsheets/d/abc123456789/edit",
        auth_mode="public_link",
    )

    assert result.source_type == "google_drive"
    assert result.auth_mode == "public_link"
    assert result.source_url == "https://docs.google.com/spreadsheets/d/abc123456789/edit"
    assert result.column_mapping["title"] == "Beta"
    assert result.column_mapping["severity"] == "Epsilon"
    assert result.column_mapping["dimension"] is None
    assert len(result.test_cases) == 1
    tc = result.test_cases[0]
    assert tc.test_id == "X-01"
    assert tc.title == "Search catalog item"
    assert tc.severity == "critical"
    assert tc.dimension == "imported"
    assert tc.valid is True

    # Explicitly unmapping severity with empty string falls back to default "high".
    unmapped = parse_spreadsheet(
        csv_data,
        filename="opaque_headers.csv",
        column_mapping={
            "test_id": "Alpha",
            "title": "Beta",
            "navigation_goal": "Gamma",
            "expected_observable_assertion": "Delta",
            "severity": "",
        },
    )
    assert unmapped.column_mapping["severity"] is None
    assert unmapped.test_cases[0].severity == "high"


def test_csv_semicolon_comma_and_latin1() -> None:
    semi_csv = (
        b"TC ID;Title;Test Steps;Expected Result;Pos/Neg;Type\n"
        b"S-01;Checkout review;Select item, open cart, click Checkout;"
        b"Order summary appears;Positive;Functional\n"
        b"S-02;Invalid promo;Enter expired code, click Apply;"
        b"Error banner appears;Negative;Functional\n"
    )
    semi_res = parse_spreadsheet(semi_csv, filename="eu_export.csv")
    assert len(semi_res.test_cases) == 2
    assert semi_res.test_cases[0].navigation_goal == "Select item, open cart, click Checkout"
    assert semi_res.test_cases[0].dimension == "happy_path"
    assert semi_res.test_cases[1].dimension == "negative_auth"

    latin1_csv = (
        "TC ID,Title,Test Steps,Expected Result\n"
        'L-01,"Caf\xe9 item, hot","Open caf\xe9 menu, pick espresso","Order total displays"\n'
    ).encode("latin-1")
    lat_res = parse_spreadsheet(latin1_csv, filename="latin1.csv")
    assert len(lat_res.test_cases) == 1
    assert lat_res.test_cases[0].title == "Café item, hot"
    assert lat_res.test_cases[0].navigation_goal == "Open café menu, pick espresso"


def test_file_validation_errors_and_legacy_xls() -> None:
    with pytest.raises(SheetImportError) as empty_err:
        parse_spreadsheet(b"", filename="empty.xlsx")
    assert empty_err.value.status_code == 400

    legacy_xls = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
    with pytest.raises(SheetImportError) as xls_err:
        parse_spreadsheet(legacy_xls, filename="legacy.xls")
    assert xls_err.value.status_code == 400
    assert (
        xls_err.value.message
        == "Legacy .xls files are not supported. Please save as .xlsx or .csv and re-upload."
    )

    oversized = b"a" * (MAX_FILE_BYTES + 1)
    with pytest.raises(SheetImportError) as size_err:
        parse_spreadsheet(oversized, filename="huge.csv")
    assert size_err.value.status_code == 400

    with pytest.raises(SheetImportError) as corrupt_err:
        parse_spreadsheet(b"PK\x03\x04not_a_real_zip", filename="broken.xlsx")
    assert corrupt_err.value.status_code == 400


def test_incomplete_row_validation_duplicate_ids_and_derived_title() -> None:
    csv_data = (
        b"TC ID,Title,Test Steps,Expected Result,Notes,Notes\n"
        b"TC-1,Valid login flow,Enter credentials and click Login,Dashboard loads,Note A,Note B\n"
        b"TC-1,Duplicate ID case,Open profile settings page,Profile form is visible,,\n"
        b",Missing expected result,Click checkout button in cart,,,\n"
        b",Short steps,Go,Result looks completely valid,,\n"
        b"TC-5,,Navigate to settings and toggle dark mode,Dark theme is applied to workspace,,\n"
    )

    result = parse_spreadsheet(csv_data, filename="validation.csv")
    assert "Notes (2)" in result.detected_headers
    assert len(result.test_cases) == 5

    c1, c2, c3, c4, c5 = result.test_cases
    assert c1.test_id == "TC-1" and c1.valid is True
    assert c2.test_id == "TC-1-2" and c2.valid is True

    # Missing expected assertion -> invalid, NOT fabricated.
    assert c3.test_id == "TC-IMP-01"
    assert c3.expected_observable_assertion == ""
    assert c3.valid is False
    assert c3.approved is False
    assert any("Expected result" in msg for msg in c3.issues)

    # Too-short steps -> invalid.
    assert c4.test_id == "TC-IMP-02"
    assert c4.valid is False
    assert c4.approved is False
    assert any("navigation goal" in msg for msg in c4.issues)

    # Empty title with valid steps -> derived title + warning.
    assert c5.test_id == "TC-5"
    assert c5.title == "Navigate to settings and toggle dark mode"
    assert c5.valid is True
    assert any("Derived title" in w for w in result.warnings)

    assert result.stats.total_rows == 5
    assert result.stats.valid_count == 3
    assert result.stats.invalid_count == 2
    assert result.stats.approved_count == 3
    assert result.stats.skipped_count == 0

    # Two-column CSV without TC ID or Title columns emits separate cases with derived titles.
    minimal_csv = (
        b"Test Steps,Expected Result\n"
        b"Open catalog and filter by low price,Cheapest product appears first\n"
        b"Click product card to inspect details,Detail page displays description\n"
    )
    minimal = parse_spreadsheet(minimal_csv, filename="minimal.csv")
    assert len(minimal.test_cases) == 2
    assert [c.test_id for c in minimal.test_cases] == ["TC-IMP-01", "TC-IMP-02"]
    assert minimal.test_cases[0].title == "Open catalog and filter by low price"
    assert minimal.test_cases[1].title == "Click product card to inspect details"
    assert any("Derived title" in w for w in minimal.warnings)


def test_password_hygiene_warning_and_redacted_safe() -> None:
    leaky_csv = (
        b"TC ID,Title,Test Steps,Expected Result\n"
        b"P-1,Demo login,Type standard_user and secret_sauce then click Login,Inventory opens\n"
        b"P-2,Alt login,Use pwd=synthetic999 on form,Error or login completes\n"
    )
    leaky = parse_spreadsheet(leaky_csv, filename="leaky.csv")
    pwd_warnings = [w for w in leaky.warnings if "[REDACTED]" in w]
    assert len(pwd_warnings) == 1
    assert "secret_sauce" not in pwd_warnings[0]
    assert "synthetic999" not in pwd_warnings[0]

    safe_csv = (
        b"TC ID,Title,Test Steps,Expected Result\n"
        b"P-1,Safe login,Enter password: [REDACTED] and click Login,Inventory page loads\n"
        b"P-2,Validation,Leave password field empty and submit,Password is required error appears\n"
    )
    safe = parse_spreadsheet(safe_csv, filename="safe.csv")
    assert not any("[REDACTED]" in w for w in safe.warnings)


def test_case_cap_truncation_warning() -> None:
    lines = ["TC ID,Title,Test Steps,Expected Result"]
    for idx in range(1, MAX_PARSED_CASES + 10):
        lines.append(
            f"TC-{idx:03d},Scenario {idx},Perform action step {idx},Expected outcome {idx}"
        )
    result = parse_spreadsheet("\n".join(lines).encode("utf-8"), filename="many.csv")
    assert len(result.test_cases) == MAX_PARSED_CASES
    assert any(str(MAX_PARSED_CASES) in w for w in result.warnings)


def test_build_import_template_xlsx_roundtrip() -> None:
    raw = build_import_template_xlsx()
    assert raw[:2] == b"PK"

    wb = load_workbook(io.BytesIO(raw), data_only=True)
    assert wb.sheetnames == ["Test Script", "Instructions"]
    wb.close()

    result = parse_spreadsheet(raw, filename="bughive-test-cases-template.xlsx")
    assert result.source_type == "excel"
    assert result.selected_sheet == "Test Script"
    assert result.header_row == 1
    assert result.warnings == []
    assert result.stats.total_rows == 3
    assert result.stats.valid_count == 3
    assert result.stats.invalid_count == 0
    assert result.stats.approved_count == 3
    assert result.stats.skipped_count == 0

    assert [c.test_id for c in result.test_cases] == ["TC-001", "TC-002", "TC-003"]
    assert [c.dimension for c in result.test_cases] == [
        "happy_path",
        "negative_auth",
        "edge_boundary",
    ]
    assert [c.severity for c in result.test_cases] == ["critical", "high", "medium"]
    assert [c.persona for c in result.test_cases] == [
        "standard_user",
        "locked_out_user",
        "standard_user",
    ]
    assert [r.req_id for r in result.requirements] == [
        "REQ-AUTH-01",
        "REQ-SEC-01",
        "REQ-CHECKOUT-01",
    ]
