"""Offline unit & FastAPI API tests for Google Drive browsing/download and test case import."""

from __future__ import annotations

import asyncio
import io
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, Self

import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from openpyxl import Workbook, load_workbook
from PIL import Image

from app.browser.schemas import BrowserRunRequest, BrowserRunResult, StepRecord
from app.core.config import Settings
from app.core.db import SitDatabase
from app.main import (
    _DRIVE_PREVIEW_CACHE,
    app,
    get_agent_builder,
    get_artifacts_dir,
    get_db,
    get_llm_factory,
    get_retriever,
)
from app.signoff.generator import SignoffNarrative
from app.signoff.google_sheets import (
    GOOGLE_DRIVE_FILE_SCOPE,
    GOOGLE_SCOPES,
    SPREADSHEET_MIME,
    XLSX_MIME,
    GoogleSheetsError,
    _read_bounded,
    _SafeGoogleRedirectHandler,
    download_drive_spreadsheet,
    list_drive_spreadsheets,
    parse_google_drive_ref,
)


class _FakeHTTPResponse:
    """Minimal context-manager HTTP response supporting chunked reads and headers."""

    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._stream = io.BytesIO(body)
        self.headers = headers or {}

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_a: object) -> None:
        return None


def _make_multisheet_xlsx() -> bytes:
    """Build a synthetic 2-sheet Excel workbook for upload & Drive preview tests."""
    wb = Workbook()
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Test Cases"
    ws1.append(
        [
            "TC ID",
            "Title",
            "Test Steps",
            "Expected Result",
            "Priority",
            "Type",
            "Reference",
            "Alt Goal",
        ]
    )
    ws1.append(
        [
            "HP-01",
            "User signs in with standard credentials",
            "Open login page, enter standard_user credentials, and click Login.",
            "Inventory catalog page is displayed with products.",
            "P1 - Critical",
            "Positive",
            "REQ-IMP-01",
            "Alternative flow: open /login and submit standard_user form.",
        ]
    )
    ws1.append(
        [
            "NEG-01",
            "Locked user cannot log in",
            "Submit locked_out_user credentials on the login form.",
            "An error banner explaining the user is locked out is shown.",
            "P2 - High",
            "Negative",
            "REQ-IMP-01",
            "Alternative flow: submit locked_out_user and observe error.",
        ]
    )

    ws2 = wb.create_sheet("Extra Cases")
    ws2.append(["TC ID", "Title", "Test Steps", "Expected Result", "Priority"])
    ws2.append(
        [
            "EDGE-01",
            "Empty cart checkout guard",
            "Open the cart with zero items and inspect checkout action.",
            "Cart list shows zero items and no order is submitted.",
            "P3 - Medium",
        ]
    )
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_csv_bytes() -> bytes:
    return (
        b"TC ID,Title,Test Steps,Expected Result,Priority,Reference\n"
        b'CSV-01,Add item to cart,"Open inventory and click Add to cart on backpack.",'
        b'"Cart badge increments to 1.",High,REQ-CART-01\n'
    )


# ---------------------------------------------------------------- Drive helpers & security tests


def test_parse_google_drive_ref_formats_and_validation() -> None:
    fid = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"
    assert parse_google_drive_ref(
        f"https://docs.google.com/spreadsheets/d/{fid}/edit#gid=12345"
    ) == (fid, "sheets", "12345")
    assert parse_google_drive_ref(
        f"https://docs.google.com/spreadsheets/u/1/d/{fid}/edit?usp=sharing&gid=7"
    ) == (fid, "sheets", "7")
    assert parse_google_drive_ref(
        f"https://drive.google.com/file/d/{fid}/view?usp=sharing"
    ) == (fid, "drive", None)
    assert parse_google_drive_ref(f"https://drive.google.com/open?id={fid}") == (
        fid,
        "drive",
        None,
    )
    assert parse_google_drive_ref(
        f"https://drive.google.com/uc?export=download&id={fid}"
    ) == (fid, "drive", None)
    assert parse_google_drive_ref(fid) == (fid, "drive", None)

    for bad in (
        "",
        "short",
        f"https://evil.example.com/spreadsheets/d/{fid}/edit",
        f"https://docs.google.com.evil.com/spreadsheets/d/{fid}/edit",
        "http://169.254.169.254/latest/meta-data",
        f"https://docs.google.com/document/d/{fid}/edit",
        "https://drive.google.com/open?id=bad",
        f"ftp://docs.google.com/spreadsheets/d/{fid}/edit",
    ):
        with pytest.raises(GoogleSheetsError) as exc:
            parse_google_drive_ref(bad)
        assert exc.value.status_code == 400
        assert exc.value.code == "invalid_google_drive_url"


def test_ssrf_redirect_handler_and_bounded_reader() -> None:
    handler = _SafeGoogleRedirectHandler()
    orig = urllib.request.Request(
        "https://www.googleapis.com/drive/v3/files/abc1234567/export",
        headers={"Authorization": "Bearer secret_tok"},
    )
    ok_req = handler.redirect_request(
        orig,
        None,
        302,
        "Found",
        {},
        "https://doc-00-aa-sheets.googleusercontent.com/export?id=1",
    )
    assert ok_req is not None
    assert ok_req.full_url.startswith("https://doc-00-aa-sheets.googleusercontent.com/")
    assert not ok_req.has_header("Authorization")

    for unsafe in (
        "http://docs.google.com/spreadsheets/d/abc1234567/export",
        "https://evil.com/steal",
        "https://google.com.evil.com/steal",
        "https://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
    ):
        with pytest.raises(GoogleSheetsError) as exc:
            handler.redirect_request(orig, None, 302, "Found", {}, unsafe)
        assert exc.value.status_code == 400
        assert exc.value.code == "unsafe_redirect"

    assert _read_bounded(_FakeHTTPResponse(b"hello"), max_bytes=16) == b"hello"
    with pytest.raises(GoogleSheetsError) as too_big:
        _read_bounded(_FakeHTTPResponse(b"x" * 2048), max_bytes=1024)
    assert too_big.value.status_code == 400
    assert too_big.value.code == "file_too_large"

    with pytest.raises(GoogleSheetsError) as header_big:
        _read_bounded(
            _FakeHTTPResponse(b"small", headers={"Content-Length": "99999999"}),
            max_bytes=1024,
        )
    assert header_big.value.status_code == 400
    assert header_big.value.code == "file_too_large"


def test_list_drive_spreadsheets_query_escaping_and_scope_check(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secrets = tmp_path / "client.json"
    secrets.write_text('{"installed":{"client_id":"cid"}}', encoding="utf-8")
    token_path = tmp_path / "tok.json"
    token_path.write_text(
        json.dumps({"token": "tok_read", "refresh_token": "r", "scopes": GOOGLE_SCOPES}),
        encoding="utf-8",
    )
    cfg = Settings(
        google_oauth_client_secrets=str(secrets),
        google_token_path=str(token_path),
    )
    fake_creds = SimpleNamespace(valid=True, token="tok_read", scopes=GOOGLE_SCOPES)
    monkeypatch.setattr(
        "app.signoff.google_sheets.Credentials.from_authorized_user_file",
        lambda *a, **k: fake_creds,
    )

    seen_urls: list[str] = []

    def _fake_open(req: urllib.request.Request, *, timeout: int = 30) -> _FakeHTTPResponse:
        seen_urls.append(req.full_url)
        assert req.headers["Authorization"] == "Bearer tok_read"
        payload = {
            "files": [
                {
                    "id": "1SheetId123456",
                    "name": "Q4 SIT Plan",
                    "mimeType": SPREADSHEET_MIME,
                    "modifiedTime": "2026-12-10T08:00:00Z",
                    "webViewLink": "https://docs.google.com/spreadsheets/d/1SheetId123456/edit",
                }
            ]
        }
        return _FakeHTTPResponse(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr("app.signoff.google_sheets._open_google_url", _fake_open)
    files = list_drive_spreadsheets(query="O'Brien\\SIT", limit=99, settings=cfg)
    assert files == [
        {
            "id": "1SheetId123456",
            "name": "Q4 SIT Plan",
            "mime_type": SPREADSHEET_MIME,
            "modified_time": "2026-12-10T08:00:00Z",
            "web_view_link": "https://docs.google.com/spreadsheets/d/1SheetId123456/edit",
        }
    ]
    parsed_qs = urllib.parse.parse_qs(urllib.parse.urlparse(seen_urls[0]).query)
    assert parsed_qs["pageSize"] == ["50"]
    assert parsed_qs["supportsAllDrives"] == ["true"]
    assert parsed_qs["includeItemsFromAllDrives"] == ["true"]
    assert r"name contains 'O\'Brien\\SIT'" in parsed_qs["q"][0]

    # Legacy drive.file-only scope -> 403 google_scope_missing
    legacy_creds = SimpleNamespace(valid=True, token="tok_old", scopes=[GOOGLE_DRIVE_FILE_SCOPE])
    monkeypatch.setattr(
        "app.signoff.google_sheets.Credentials.from_authorized_user_file",
        lambda *a, **k: legacy_creds,
    )
    with pytest.raises(GoogleSheetsError) as exc403:
        list_drive_spreadsheets(settings=cfg)
    assert exc403.value.status_code == 403
    assert exc403.value.code == "google_scope_missing"


def test_download_drive_spreadsheet_authenticated_and_public_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fid = "1SheetDownloadId999"
    xlsx_bytes = _make_multisheet_xlsx()

    # 1. Authenticated OAuth: native Google Sheet export, raw .xlsx download, unsupported mime
    secrets = tmp_path / "client.json"
    secrets.write_text('{"installed":{"client_id":"cid"}}', encoding="utf-8")
    token_path = tmp_path / "tok.json"
    token_path.write_text(
        json.dumps({"token": "tok_ok", "refresh_token": "r", "scopes": GOOGLE_SCOPES}),
        encoding="utf-8",
    )
    cfg_auth = Settings(
        google_oauth_client_secrets=str(secrets),
        google_token_path=str(token_path),
    )
    monkeypatch.setattr(
        "app.signoff.google_sheets.Credentials.from_authorized_user_file",
        lambda *a, **k: SimpleNamespace(valid=True, token="tok_ok", scopes=GOOGLE_SCOPES),
    )

    def _open_sheet(req: urllib.request.Request, *, timeout: int = 30) -> _FakeHTTPResponse:
        if "/export?" in req.full_url:
            return _FakeHTTPResponse(xlsx_bytes, {"Content-Type": XLSX_MIME})
        return _FakeHTTPResponse(
            json.dumps(
                {
                    "id": fid,
                    "name": "Checkout SIT",
                    "mimeType": SPREADSHEET_MIME,
                    "webViewLink": f"https://docs.google.com/spreadsheets/d/{fid}/edit",
                }
            ).encode("utf-8")
        )

    monkeypatch.setattr("app.signoff.google_sheets._open_google_url", _open_sheet)
    dl_sheet = download_drive_spreadsheet(
        f"https://docs.google.com/spreadsheets/d/{fid}/edit", settings=cfg_auth
    )
    assert dl_sheet["bytes"] == xlsx_bytes
    assert dl_sheet["filename"] == "Checkout SIT.xlsx"
    assert dl_sheet["auth_mode"] == "oauth"
    assert dl_sheet["file_id"] == fid

    def _open_raw_xlsx(req: urllib.request.Request, *, timeout: int = 30) -> _FakeHTTPResponse:
        if "alt=media" in req.full_url:
            return _FakeHTTPResponse(xlsx_bytes, {"Content-Type": XLSX_MIME})
        return _FakeHTTPResponse(
            json.dumps(
                {
                    "id": fid,
                    "name": "uploaded_cases.xlsx",
                    "mimeType": XLSX_MIME,
                    "webViewLink": f"https://drive.google.com/file/d/{fid}/view",
                }
            ).encode("utf-8")
        )

    monkeypatch.setattr("app.signoff.google_sheets._open_google_url", _open_raw_xlsx)
    dl_raw = download_drive_spreadsheet(fid, settings=cfg_auth)
    assert dl_raw["filename"] == "uploaded_cases.xlsx"
    assert dl_raw["auth_mode"] == "oauth"

    def _open_unsupported(req: urllib.request.Request, *, timeout: int = 30) -> _FakeHTTPResponse:
        return _FakeHTTPResponse(
            json.dumps({"id": fid, "name": "spec.pdf", "mimeType": "application/pdf"}).encode(
                "utf-8"
            )
        )

    monkeypatch.setattr("app.signoff.google_sheets._open_google_url", _open_unsupported)
    with pytest.raises(GoogleSheetsError) as bad_mime:
        download_drive_spreadsheet(fid, settings=cfg_auth)
    assert bad_mime.value.status_code == 400
    assert bad_mime.value.code == "unsupported_drive_file"

    # 2. Public link fallback (unconfigured Google OAuth)
    cfg_public = Settings(
        google_oauth_client_secrets="",
        google_service_account_file="",
        google_token_path=str(tmp_path / "missing.json"),
    )

    def _open_public_sheet(req: urllib.request.Request, *, timeout: int = 30) -> _FakeHTTPResponse:
        assert "docs.google.com/spreadsheets/d/" in req.full_url
        return _FakeHTTPResponse(
            xlsx_bytes,
            {
                "Content-Type": XLSX_MIME,
                "Content-Disposition": 'attachment; filename="Public_SIT.xlsx"',
            },
        )

    monkeypatch.setattr("app.signoff.google_sheets._open_google_url", _open_public_sheet)
    dl_pub = download_drive_spreadsheet(
        f"https://docs.google.com/spreadsheets/d/{fid}/edit#gid=0", settings=cfg_public
    )
    assert dl_pub["auth_mode"] == "public_link"
    assert dl_pub["filename"] == "Public_SIT.xlsx"
    assert dl_pub["bytes"] == xlsx_bytes

    # Bare ID that is actually a public Google Sheet: drive uc -> HTML, falls back to sheets export
    def _open_bare_id_sheet(req: urllib.request.Request, *, timeout: int = 30) -> _FakeHTTPResponse:
        if "drive.google.com/uc" in req.full_url:
            return _FakeHTTPResponse(
                b"<!doctype html><html>Sign in</html>", {"Content-Type": "text/html"}
            )
        return _FakeHTTPResponse(xlsx_bytes, {"Content-Type": XLSX_MIME})

    monkeypatch.setattr("app.signoff.google_sheets._open_google_url", _open_bare_id_sheet)
    dl_bare = download_drive_spreadsheet(fid, settings=cfg_public)
    assert dl_bare["auth_mode"] == "public_link"
    assert dl_bare["filename"] == f"google-sheet-{fid[:8]}.xlsx"

    # Private file returns HTML login page -> 403 google_drive_private
    monkeypatch.setattr(
        "app.signoff.google_sheets._open_google_url",
        lambda req, timeout=30: _FakeHTTPResponse(
            b"<html><head><title>Google Sign-In</title></head></html>",
            {"Content-Type": "text/html; charset=utf-8"},
        ),
    )
    with pytest.raises(GoogleSheetsError) as priv:
        download_drive_spreadsheet(
            f"https://docs.google.com/spreadsheets/d/{fid}/edit", settings=cfg_public
        )
    assert priv.value.status_code == 403
    assert priv.value.code == "google_drive_private"

    # Authenticated 404 / 403 errors map cleanly without leaking OAuth token
    def _raise_http(code: int) -> Any:
        def _opener(req: urllib.request.Request, *, timeout: int = 30) -> Any:
            raise urllib.error.HTTPError(
                req.full_url, code, "Error", {}, io.BytesIO(b"denied")  # type: ignore[arg-type]
            )

        return _opener

    monkeypatch.setattr("app.signoff.google_sheets._open_google_url", _raise_http(404))
    with pytest.raises(GoogleSheetsError) as err404:
        download_drive_spreadsheet(fid, settings=cfg_auth)
    assert err404.value.status_code == 404
    assert "tok_ok" not in err404.value.message

    monkeypatch.setattr("app.signoff.google_sheets._open_google_url", _raise_http(403))
    with pytest.raises(GoogleSheetsError) as err403:
        download_drive_spreadsheet(fid, settings=cfg_auth)
    assert err403.value.status_code == 403
    assert "tok_ok" not in err403.value.message


# ---------------------------------------------------------------- FastAPI import & direct execute


class _FakeSignoffLLM:
    def with_structured_output(self, schema: Any, **_: Any) -> RunnableLambda:
        def _answer(_msgs: Any) -> Any:
            if schema is SignoffNarrative:
                return SignoffNarrative(
                    executive_summary=[
                        "All imported cases passed.",
                        "Zero blocking defects found.",
                        "RTM coverage is complete.",
                        "Ready for release.",
                    ],
                    release_recommendation_note="Proceed with release.",
                )
            raise AssertionError(f"unexpected schema {schema}")

        async def _aanswer(msgs: Any) -> Any:
            return _answer(msgs)

        return RunnableLambda(_answer, afunc=_aanswer)


class _PassingBrowserAgent:
    seen: ClassVar[list[BrowserRunRequest]] = []

    def __init__(self, artifacts_dir: Path, project_root: Path) -> None:
        self.artifacts_dir = artifacts_dir
        self.project_root = project_root

    async def stream_run(self, request: BrowserRunRequest) -> AsyncIterator[dict[str, Any]]:
        _PassingBrowserAgent.seen.append(request)
        browser_run = f"run_{request.test_case_id}"
        shot = self.artifacts_dir / "runs" / browser_run / "step_01.webp"
        shot.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), "green").save(shot, format="WEBP")
        shot_rel = shot.relative_to(self.project_root).as_posix()
        yield {
            "event": "browser.started",
            "data": {"run_id": browser_run, "test_case_id": request.test_case_id},
        }
        await asyncio.sleep(0)
        step = StepRecord(
            step=1,
            url=request.start_url,
            action="finish",
            thought="Verified assertion directly.",
            outcome="in_progress",
            screenshot_path=shot_rel,
        )
        yield {
            "event": "browser.step_completed",
            "data": {"run_id": browser_run, **step.model_dump()},
        }
        result = BrowserRunResult(
            run_id=browser_run,
            test_case_id=request.test_case_id,
            test_id=request.test_id,
            worker_name=request.worker_name,
            persona=request.persona,
            outcome="test_passed",
            steps_taken=1,
            max_steps=15,
            evidence_summary="Observed expected page state.",
            trajectory=[step],
            final_screenshot_path=shot_rel,
        )
        yield {"event": "browser.completed", "data": result.model_dump(mode="json")}


class _FakeRetriever:
    def collection_points_count(self) -> int:
        return 0


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    db = SitDatabase(tmp_path / "import_api.sqlite")
    asyncio.run(db.init())
    artifacts = tmp_path / "artifacts"
    llm = _FakeSignoffLLM()
    _PassingBrowserAgent.seen = []
    _DRIVE_PREVIEW_CACHE.clear()
    app.dependency_overrides = {
        get_db: lambda: db,
        get_retriever: lambda: _FakeRetriever(),
        get_llm_factory: lambda: lambda *a, **k: llm,
        get_artifacts_dir: lambda: artifacts,
        get_agent_builder: lambda: lambda d: _PassingBrowserAgent(d, tmp_path),
    }
    yield TestClient(app, base_url="http://localhost")
    app.dependency_overrides = {}
    _DRIVE_PREVIEW_CACHE.clear()


def test_template_drive_files_and_preview_endpoints(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. GET /api/test-cases/import-template
    tpl = client.get("/api/test-cases/import-template")
    assert tpl.status_code == 200
    assert tpl.content.startswith(b"PK")
    assert 'filename="bughive-test-cases-template.xlsx"' in tpl.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(tpl.content), data_only=True)
    assert len(wb.sheetnames) >= 1

    # 2. GET /api/google/drive/files (unconfigured -> 501, mocked -> 200)
    assert client.get("/api/google/drive/files").status_code == 501
    monkeypatch.setattr(
        "app.main.list_drive_spreadsheets",
        lambda *, query="", limit=25: [
            {
                "id": "1DriveFile12345",
                "name": f"SIT Plan ({query})",
                "mime_type": SPREADSHEET_MIME,
                "modified_time": "2026-12-12T10:00:00Z",
                "web_view_link": "https://docs.google.com/spreadsheets/d/1DriveFile12345/edit",
            }
        ],
    )
    listed = client.get("/api/google/drive/files", params={"q": "checkout", "limit": 10})
    assert listed.status_code == 200
    assert listed.json()["files"][0]["id"] == "1DriveFile12345"

    # Create a run to preview against
    rid = client.post(
        "/api/runs",
        json={"title": "Import Preview Run", "preset": "saucedemo"},
    ).json()["id"]

    # 3. POST /api/runs/{id}/test-cases/import/preview-file (.xlsx, sheet switching, mapping, .csv)
    xlsx_bytes = _make_multisheet_xlsx()
    prev_xlsx = client.post(
        f"/api/runs/{rid}/test-cases/import/preview-file",
        files={
            "file": (
                "suite.xlsx",
                xlsx_bytes,
                XLSX_MIME,
            )
        },
    )
    assert prev_xlsx.status_code == 200
    data = prev_xlsx.json()
    assert data["source_type"] == "excel"
    assert data["selected_sheet"] == "Test Cases"
    assert set(data["available_sheets"]) == {"Test Cases", "Extra Cases"}
    assert len(data["test_cases"]) == 2
    assert data["test_cases"][0]["test_id"] == "HP-01"

    # Switch to second sheet
    prev_sheet2 = client.post(
        f"/api/runs/{rid}/test-cases/import/preview-file",
        files={"file": ("suite.xlsx", xlsx_bytes, XLSX_MIME)},
        data={"sheet_name": "Extra Cases"},
    )
    assert prev_sheet2.status_code == 200
    assert prev_sheet2.json()["selected_sheet"] == "Extra Cases"
    assert [c["test_id"] for c in prev_sheet2.json()["test_cases"]] == ["EDGE-01"]

    # Override column_mapping to point navigation_goal at Alt Goal
    prev_mapped = client.post(
        f"/api/runs/{rid}/test-cases/import/preview-file",
        files={"file": ("suite.xlsx", xlsx_bytes, XLSX_MIME)},
        data={"column_mapping": json.dumps({"navigation_goal": "Alt Goal"})},
    )
    assert prev_mapped.status_code == 200
    assert "Alternative flow:" in prev_mapped.json()["test_cases"][0]["navigation_goal"]

    # Invalid column_mapping JSON -> 400
    bad_map = client.post(
        f"/api/runs/{rid}/test-cases/import/preview-file",
        files={"file": ("suite.xlsx", xlsx_bytes, XLSX_MIME)},
        data={"column_mapping": "{bad json"},
    )
    assert bad_map.status_code == 400

    # CSV upload
    prev_csv = client.post(
        f"/api/runs/{rid}/test-cases/import/preview-file",
        files={"file": ("cases.csv", _make_csv_bytes(), "text/csv")},
    )
    assert prev_csv.status_code == 200
    assert prev_csv.json()["source_type"] == "csv"
    assert prev_csv.json()["test_cases"][0]["test_id"] == "CSV-01"

    # 4. POST /api/runs/{id}/test-cases/import/preview-google-drive (mocked download + cache hit)
    dl_calls = 0

    def _fake_download(url_or_id: str) -> dict[str, Any]:
        nonlocal dl_calls
        dl_calls += 1
        return {
            "bytes": xlsx_bytes,
            "filename": "Drive_SIT.xlsx",
            "source_url": "https://docs.google.com/spreadsheets/d/1DriveCacheTest99/edit",
            "auth_mode": "public_link",
            "file_id": "1DriveCacheTest99",
        }

    monkeypatch.setattr("app.main.download_drive_spreadsheet", _fake_download)

    drive_url = "https://docs.google.com/spreadsheets/d/1DriveCacheTest99/edit#gid=0"
    p1 = client.post(
        f"/api/runs/{rid}/test-cases/import/preview-google-drive",
        json={"url_or_id": drive_url},
    )
    assert p1.status_code == 200
    assert p1.json()["source_type"] == "google_drive"
    assert p1.json()["auth_mode"] == "public_link"
    assert dl_calls == 1

    # Second preview on same file with different sheet hits in-memory cache
    p2 = client.post(
        f"/api/runs/{rid}/test-cases/import/preview-google-drive",
        json={"url_or_id": "1DriveCacheTest99", "sheet_name": "Extra Cases"},
    )
    assert p2.status_code == 200
    assert p2.json()["selected_sheet"] == "Extra Cases"
    assert dl_calls == 1

    # Invalid Drive URL -> 400
    bad_drive = client.post(
        f"/api/runs/{rid}/test-cases/import/preview-google-drive",
        json={"url_or_id": "https://evil.example.com/sheet.xlsx"},
    )
    assert bad_drive.status_code == 400


def test_commit_replace_append_and_direct_execute_signoff_without_generate(
    client: TestClient,
) -> None:
    created = client.post(
        "/api/runs",
        json={"title": "Direct Import Run", "preset": "saucedemo"},
    )
    assert created.status_code == 201
    rid = created.json()["id"]
    assert created.json()["status"] == "draft"
    assert created.json()["swarm_events"] == []

    # Commit (replace) directly on draft run — NEVER calling /generate
    replace_res = client.post(
        f"/api/runs/{rid}/test-cases/import/commit",
        json={
            "mode": "replace",
            "test_cases": [
                {
                    "id": "stale_external_id_must_be_ignored",
                    "test_id": "HP-01",
                    "dimension": "happy_path",
                    "title": "Standard login succeeds",
                    "severity": "high",
                    "persona": "standard_user",
                    "preconditions": "User starts on login screen.",
                    "navigation_goal": "Enter standard_user credentials and click Login.",
                    "expected_observable_assertion": "Products catalog page is shown.",
                    "source_req_ids": ["REQ-IMP-01"],
                    "approved": True,
                },
                {
                    "test_id": "",
                    "dimension": "imported",
                    "title": "Add backpack to cart",
                    "severity": "medium",
                    "persona": "standard_user",
                    "navigation_goal": "Log in and click Add to cart on the backpack.",
                    "expected_observable_assertion": "Cart badge displays count 1.",
                    "source_req_ids": ["REQ-IMP-01"],
                    "approved": True,
                },
            ],
            "requirements": [
                {
                    "req_id": "REQ-IMP-01",
                    "title": "Core Login & Cart",
                    "source": "pasted",
                    "version": "imported-sheet",
                    "excerpt": "Core Login & Cart",
                }
            ],
            "source_note": {
                "kind": "source",
                "label": "Imported Excel",
                "detail": "Imported 2 cases from suite.xlsx (Test Cases).",
            },
        },
    )
    assert replace_res.status_code == 200
    run = replace_res.json()
    assert run["status"] == "planned"
    assert run["swarm_events"] == []
    assert [tc["test_id"] for tc in run["test_cases"]] == ["HP-01", "TC-IMP-01"]
    assert all(tc["id"] != "stale_external_id_must_be_ignored" for tc in run["test_cases"])
    assert [r["req_id"] for r in run["requirements"]] == ["REQ-IMP-01"]
    assert len(run["spec_notes"]) == 1
    assert run["spec_notes"][0]["label"] == "Imported Excel"

    # Directly execute imported cases WITHOUT ever calling /generate!
    exec_res = client.post(f"/api/runs/{rid}/execute", json={"concurrency": 2, "headless": True})
    assert exec_res.status_code == 200
    events = _parse_sse(exec_res.text)
    assert sum(1 for name, _ in events if name == "browser.completed") == 2
    assert events[-2] == ("signoff.completed", {"run_id": rid, "verdict": "GO"})
    assert events[-1] == (
        "execution.completed",
        {"run_id": rid, "status": "completed", "executed": 2},
    )

    # Compute sign-off deterministically from imported execution artifacts
    signoff = client.post(f"/api/runs/{rid}/signoff")
    assert signoff.status_code == 200
    report = signoff.json()
    assert report["verdict"] == "GO"
    assert report["counts"]["executed"] == 2
    assert report["counts"]["passed"] == 2
    assert report["rtm"] == [
        {
            "req_id": "REQ-IMP-01",
            "title": "Core Login & Cart",
            "test_ids": ["HP-01", "TC-IMP-01"],
            "status": "PASSED",
        }
    ]
    signed_run = client.get(f"/api/runs/{rid}").json()
    assert signed_run["status"] == "signed_off"
    existing_ids = [tc["id"] for tc in signed_run["test_cases"]]

    # Append more imported cases: preserves existing cases/executions, dedups test_id & req_id,
    # resets signoff=None and transitions signed_off -> completed (since executions exist)
    append_res = client.post(
        f"/api/runs/{rid}/test-cases/import/commit",
        json={
            "mode": "append",
            "test_cases": [
                {
                    "test_id": "HP-01",
                    "dimension": "happy_path",
                    "title": "Duplicate ID gets suffixed",
                    "severity": "medium",
                    "persona": "standard_user",
                    "navigation_goal": "Open inventory and sort items by price.",
                    "expected_observable_assertion": "Items sort ascending by price.",
                    "source_req_ids": ["REQ-IMP-02"],
                    "approved": True,
                },
                {
                    "test_id": "",
                    "dimension": "imported",
                    "title": "Blank ID gets next sequential TC-IMP",
                    "severity": "low",
                    "persona": "standard_user",
                    "navigation_goal": "Open sidebar menu and verify Logout link.",
                    "expected_observable_assertion": "Logout menu option is visible.",
                    "source_req_ids": ["REQ-IMP-01"],
                    "approved": True,
                },
            ],
            "requirements": [
                {
                    "req_id": "REQ-IMP-01",
                    "title": "Duplicate req should not duplicate",
                    "source": "pasted",
                    "version": "imported-sheet",
                    "excerpt": "Duplicate",
                },
                {
                    "req_id": "REQ-IMP-02",
                    "title": "Sorting & Navigation",
                    "source": "pasted",
                    "version": "imported-sheet",
                    "excerpt": "Sorting",
                },
            ],
            "source_note": {
                "kind": "source",
                "label": "Imported Google Drive",
                "detail": "Appended 2 cases from Drive_SIT.xlsx.",
            },
        },
    )
    assert append_res.status_code == 200
    appended = append_res.json()
    assert [tc["id"] for tc in appended["test_cases"][:2]] == existing_ids
    assert [tc["test_id"] for tc in appended["test_cases"]] == [
        "HP-01",
        "TC-IMP-01",
        "HP-01-2",
        "TC-IMP-02",
    ]
    assert [r["req_id"] for r in appended["requirements"]] == ["REQ-IMP-01", "REQ-IMP-02"]
    assert len(appended["executions"]) == 2
    assert appended["signoff"] is None
    assert appended["status"] == "completed"
    assert [n["label"] for n in appended["spec_notes"]] == [
        "Imported Excel",
        "Imported Google Drive",
    ]

    # Busy run rejects commit with 409
    db = app.dependency_overrides[get_db]()
    asyncio.run(db.update_run_fields(rid, status="executing"))
    busy = client.post(
        f"/api/runs/{rid}/test-cases/import/commit",
        json={
            "mode": "replace",
            "test_cases": [
                {
                    "test_id": "X-01",
                    "title": "Blocked while executing",
                    "navigation_goal": "Open app homepage.",
                    "expected_observable_assertion": "Homepage renders.",
                }
            ],
        },
    )
    assert busy.status_code == 409
