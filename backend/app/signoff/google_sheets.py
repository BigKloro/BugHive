"""Google Drive / Google Sheets upload, browse, download & OAuth 2.0 integration."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Literal

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow

from app.core.config import Settings, get_settings

DRIVE_UPLOAD_URL = (
    "https://www.googleapis.com/upload/drive/v3/files"
    "?uploadType=multipart&fields=id,webViewLink,name"
)
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
GOOGLE_DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"
GOOGLE_DRIVE_READONLY_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
GOOGLE_SCOPES = [GOOGLE_DRIVE_FILE_SCOPE, GOOGLE_DRIVE_READONLY_SCOPE]
OAUTH_REDIRECT_URI = "http://localhost:8000/api/google/callback"
SPREADSHEET_MIME = "application/vnd.google-apps.spreadsheet"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
XLSM_MIME = "application/vnd.ms-excel.sheet.macroEnabled.12"
CSV_MIME = "text/csv"
MAX_DRIVE_DOWNLOAD_BYTES = 15 * 1024 * 1024

_IMPORTABLE_BINARY_MIMES = frozenset({XLSX_MIME, XLSM_MIME, CSV_MIME})
_IMPORTABLE_EXTENSIONS = (".xlsx", ".xlsm", ".csv")
_BARE_FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,120}$")
_SHEETS_PATH_RE = re.compile(
    r"^/spreadsheets/(?:u/\d+/)?d/([A-Za-z0-9_-]{10,120})(?:/|$)"
)
_DRIVE_FILE_PATH_RE = re.compile(
    r"^/(?:u/\d+/)?file/d/([A-Za-z0-9_-]{10,120})(?:/|$)"
)
_DRIVE_QUERY_PATH_RE = re.compile(r"^/(?:u/\d+/)?(?:open|uc)/?$")
_GID_RE = re.compile(r"^\d+$")
_PRIVATE_FILE_MESSAGE = (
    "This Google Drive file is private or requires sign-in. Set sharing to "
    "'Anyone with the link (Viewer)' or connect Google Drive in Settings."
)


class GoogleSheetsError(Exception):
    """Structured error raised by Google OAuth / Drive operations."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


def _resolve_optional_file(raw_path: str, settings: Settings) -> Path | None:
    cleaned = raw_path.strip()
    if not cleaned:
        return None
    p = Path(cleaned)
    resolved = p if p.is_absolute() else settings.project_root / p
    return resolved if resolved.is_file() else None


def _detect_mode(
    settings: Settings,
) -> tuple[Literal["service_account", "oauth"] | None, Path | None]:
    sa_path = _resolve_optional_file(settings.google_service_account_file, settings)
    if sa_path is not None:
        return "service_account", sa_path
    oauth_path = _resolve_optional_file(settings.google_oauth_client_secrets, settings)
    if oauth_path is not None:
        return "oauth", oauth_path
    return None, None


def _token_file_scopes(token_path: Path) -> list[str] | None:
    try:
        data = json.loads(token_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    scopes = data.get("scopes")
    if isinstance(scopes, list):
        return [str(s) for s in scopes]
    return None


def google_status(settings: Settings | None = None) -> dict[str, Any]:
    """Return current Google Drive / Sheets integration status without network calls."""
    cfg = settings or get_settings()
    mode, _ = _detect_mode(cfg)
    if mode == "service_account":
        return {
            "configured": True,
            "connected": True,
            "mode": "service_account",
            "can_import": True,
        }
    if mode == "oauth":
        token_path = cfg.resolved_google_token_path
        connected = token_path.is_file()
        can_import = False
        if connected:
            scopes = _token_file_scopes(token_path)
            can_import = scopes is not None and GOOGLE_DRIVE_READONLY_SCOPE in scopes
        return {
            "configured": True,
            "connected": connected,
            "mode": "oauth",
            "can_import": can_import,
        }
    return {
        "configured": False,
        "connected": False,
        "mode": None,
        "can_import": False,
    }


def build_oauth_url(settings: Settings | None = None) -> tuple[str, str]:
    """Build Google OAuth2 authorization URL and CSRF state token."""
    cfg = settings or get_settings()
    oauth_path = _resolve_optional_file(cfg.google_oauth_client_secrets, cfg)
    if oauth_path is None:
        raise GoogleSheetsError(
            501,
            "google_not_configured",
            "Google OAuth client secrets file is not configured.",
        )
    flow = Flow.from_client_secrets_file(
        str(oauth_path),
        scopes=GOOGLE_SCOPES,
        redirect_uri=OAUTH_REDIRECT_URI,
    )
    auth_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    return str(auth_url), str(state)


def complete_oauth_callback(
    code: str,
    state: str,
    expected_state: str | None = None,
    settings: Settings | None = None,
) -> None:
    """Exchange OAuth authorization code for credentials and persist token JSON."""
    if expected_state is not None and state != expected_state:
        raise GoogleSheetsError(400, "invalid_oauth_state", "Invalid or expired OAuth state.")
    if not code.strip():
        raise GoogleSheetsError(400, "missing_oauth_code", "Missing OAuth authorization code.")

    cfg = settings or get_settings()
    oauth_path = _resolve_optional_file(cfg.google_oauth_client_secrets, cfg)
    if oauth_path is None:
        raise GoogleSheetsError(
            501,
            "google_not_configured",
            "Google OAuth client secrets file is not configured.",
        )

    flow = Flow.from_client_secrets_file(
        str(oauth_path),
        scopes=GOOGLE_SCOPES,
        redirect_uri=OAUTH_REDIRECT_URI,
        state=state,
    )
    try:
        flow.fetch_token(code=code)
    except Exception as exc:
        raise GoogleSheetsError(
            502,
            "oauth_exchange_failed",
            f"Failed to exchange Google OAuth code: {exc}",
        ) from exc

    token_path = cfg.resolved_google_token_path
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(flow.credentials.to_json(), encoding="utf-8")


def disconnect_google(settings: Settings | None = None) -> None:
    """Remove stored Google OAuth token file if present."""
    cfg = settings or get_settings()
    cfg.resolved_google_token_path.unlink(missing_ok=True)


def _acquire_access_token(cfg: Settings, *, require_read: bool = False) -> str:
    mode, cred_path = _detect_mode(cfg)
    if mode is None or cred_path is None:
        raise GoogleSheetsError(
            501,
            "google_not_configured",
            (
                "Google Sheets is not configured. "
                "Set GOOGLE_OAUTH_CLIENT_SECRETS or GOOGLE_SERVICE_ACCOUNT_FILE."
            ),
        )

    if mode == "service_account":
        try:
            creds = service_account.Credentials.from_service_account_file(
                str(cred_path),
                scopes=GOOGLE_SCOPES,
            )
            if not creds.valid:
                creds.refresh(Request())
        except GoogleAuthError as exc:
            raise GoogleSheetsError(
                502,
                "google_auth_failed",
                f"Service account authentication failed: {exc}",
            ) from exc
        if not creds.token:
            raise GoogleSheetsError(
                502, "google_auth_failed", "Service account produced no access token."
            )
        return str(creds.token)

    token_path = cfg.resolved_google_token_path
    if not token_path.is_file():
        raise GoogleSheetsError(
            401,
            "google_not_connected",
            "Google Drive is not connected. Authorize in Settings first.",
        )
    try:
        oauth_creds = Credentials.from_authorized_user_file(str(token_path))
    except Exception as exc:
        raise GoogleSheetsError(
            401,
            "google_not_connected",
            f"Stored Google OAuth token is invalid: {exc}",
        ) from exc

    if require_read:
        granted_scopes = getattr(oauth_creds, "scopes", None)
        if granted_scopes is None:
            granted_scopes = _token_file_scopes(token_path)
        if granted_scopes is not None and GOOGLE_DRIVE_READONLY_SCOPE not in granted_scopes:
            raise GoogleSheetsError(
                403,
                "google_scope_missing",
                (
                    "Google Drive read permission is missing. "
                    "Reconnect Google Drive in Settings to import private files."
                ),
            )

    if not oauth_creds.valid:
        if oauth_creds.expired and oauth_creds.refresh_token:
            try:
                oauth_creds.refresh(Request())
                token_path.write_text(oauth_creds.to_json(), encoding="utf-8")
            except GoogleAuthError as exc:
                raise GoogleSheetsError(
                    401,
                    "google_token_refresh_failed",
                    f"Google OAuth token expired and refresh failed: {exc}",
                ) from exc
        else:
            raise GoogleSheetsError(
                401,
                "google_not_connected",
                "Google OAuth token expired and cannot be refreshed. Reconnect in Settings.",
            )

    if not oauth_creds.token:
        raise GoogleSheetsError(401, "google_not_connected", "No Google access token available.")
    return str(oauth_creds.token)


def _is_allowed_google_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    host = hostname.lower().rstrip(".")
    return host in {"google.com", "googleusercontent.com"} or host.endswith(
        (".google.com", ".googleusercontent.com")
    )


class _SafeGoogleRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Redirect handler allowing only HTTPS redirects to Google-owned download hosts."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        parsed = urllib.parse.urlparse(resolved)
        if parsed.scheme != "https" or not _is_allowed_google_host(parsed.hostname):
            raise GoogleSheetsError(
                400,
                "unsafe_redirect",
                (
                    "Blocked redirect to untrusted host "
                    f"({parsed.scheme or 'unknown'}://{parsed.hostname or 'unknown'})."
                ),
            )
        new_req = super().redirect_request(req, fp, code, msg, headers, resolved)
        if new_req is not None:
            orig_host = urllib.parse.urlparse(req.full_url).hostname
            if parsed.hostname != orig_host:
                new_req.remove_header("Authorization")
        return new_req


def _open_google_url(req: urllib.request.Request, *, timeout: int = 30) -> Any:
    opener = urllib.request.build_opener(_SafeGoogleRedirectHandler())
    return opener.open(req, timeout=timeout)


def _read_bounded(resp: Any, max_bytes: int = MAX_DRIVE_DOWNLOAD_BYTES) -> bytes:
    """Stream response body up to `max_bytes`, aborting with HTTP 400 on oversize files."""
    headers = getattr(resp, "headers", None)
    if headers is not None:
        raw_len = headers.get("Content-Length")
        if raw_len:
            try:
                if int(raw_len) > max_bytes:
                    raise GoogleSheetsError(
                        400,
                        "file_too_large",
                        f"Google Drive file exceeds the {max_bytes // (1024 * 1024)} MB limit.",
                    )
            except ValueError:
                pass

    chunks: list[bytes] = []
    total = 0
    chunk_size = 64 * 1024
    while True:
        chunk = resp.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise GoogleSheetsError(
                400,
                "file_too_large",
                f"Google Drive file exceeds the {max_bytes // (1024 * 1024)} MB limit.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def parse_google_drive_ref(
    url_or_id: str,
) -> tuple[str, Literal["sheets", "drive"], str | None]:
    """Parse a Google Sheets URL, Google Drive file URL, or bare file ID."""
    cleaned = (url_or_id or "").strip()
    if not cleaned:
        raise GoogleSheetsError(
            400,
            "invalid_google_drive_url",
            "Please provide a Google Sheets URL, Google Drive link, or file ID.",
        )

    if _BARE_FILE_ID_RE.match(cleaned):
        return cleaned, "drive", None

    parsed = urllib.parse.urlparse(cleaned)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme not in {"http", "https"} or not host:
        raise GoogleSheetsError(
            400,
            "invalid_google_drive_url",
            "Invalid Google Drive reference. Paste a Google Sheets/Drive URL or file ID.",
        )

    if host == "docs.google.com":
        match = _SHEETS_PATH_RE.match(parsed.path)
        if not match:
            raise GoogleSheetsError(
                400,
                "invalid_google_drive_url",
                (
                    "URL is not a Google Sheets link. "
                    "Paste a docs.google.com/spreadsheets/d/... or drive.google.com file link."
                ),
            )
        file_id = match.group(1)
        query_gid = (urllib.parse.parse_qs(parsed.query).get("gid") or [None])[0]
        frag_gid = (urllib.parse.parse_qs(parsed.fragment).get("gid") or [None])[0]
        raw_gid = query_gid or frag_gid
        gid = raw_gid if (raw_gid and _GID_RE.match(raw_gid)) else None
        return file_id, "sheets", gid

    if host == "drive.google.com":
        match = _DRIVE_FILE_PATH_RE.match(parsed.path)
        if match:
            return match.group(1), "drive", None
        if _DRIVE_QUERY_PATH_RE.match(parsed.path):
            file_id = (urllib.parse.parse_qs(parsed.query).get("id") or [""])[0].strip()
            if _BARE_FILE_ID_RE.match(file_id):
                return file_id, "drive", None
        raise GoogleSheetsError(
            400,
            "invalid_google_drive_url",
            "Could not find a valid file ID in this Google Drive URL.",
        )

    raise GoogleSheetsError(
        400,
        "invalid_google_drive_url",
        (
            "Only Google Sheets (docs.google.com) and Google Drive (drive.google.com) "
            "links are allowed."
        ),
    )


def list_drive_spreadsheets(
    *,
    query: str = "",
    limit: int = 25,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """List Google Sheets, Excel (.xlsx/.xlsm), and CSV files in the user's Google Drive."""
    cfg = settings or get_settings()
    token = _acquire_access_token(cfg, require_read=True)
    page_size = max(1, min(50, int(limit)))

    mime_clause = (
        f"(mimeType='{SPREADSHEET_MIME}' "
        f"or mimeType='{XLSX_MIME}' "
        f"or mimeType='{XLSM_MIME}' "
        f"or mimeType='{CSV_MIME}') and trashed=false"
    )
    cleaned_q = (query or "").strip()
    if cleaned_q:
        escaped = cleaned_q.replace("\\", "\\\\").replace("'", "\\'")
        q_filter = f"{mime_clause} and name contains '{escaped}'"
    else:
        q_filter = mime_clause

    params = urllib.parse.urlencode(
        {
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
            "orderBy": "modifiedTime desc",
            "pageSize": str(page_size),
            "fields": "files(id,name,mimeType,modifiedTime,webViewLink)",
            "q": q_filter,
        }
    )
    req = urllib.request.Request(
        f"{DRIVE_FILES_URL}?{params}",
        method="GET",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with _open_google_url(req, timeout=30) as resp:
            raw = _read_bounded(resp, max_bytes=2 * 1024 * 1024).decode("utf-8")
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise GoogleSheetsError(
                401,
                "google_not_connected",
                "Google Drive authorization expired. Reconnect in Settings.",
            ) from exc
        if exc.code == 403:
            raise GoogleSheetsError(
                403,
                "google_drive_forbidden",
                "Google Drive denied file listing. Reconnect Google Drive in Settings.",
            ) from exc
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise GoogleSheetsError(
            502,
            "google_drive_list_failed",
            f"Google Drive returned HTTP {exc.code}: {detail}",
        ) from exc
    except urllib.error.URLError as exc:
        raise GoogleSheetsError(
            502,
            "google_drive_list_failed",
            f"Google Drive connection failed: {exc.reason}",
        ) from exc

    try:
        payload = json.loads(raw)
        files = payload.get("files", [])
        if not isinstance(files, list):
            raise TypeError("files is not a list")
    except (json.JSONDecodeError, TypeError, AttributeError) as exc:
        raise GoogleSheetsError(
            502,
            "google_drive_invalid_response",
            "Google Drive returned an unexpected file list payload.",
        ) from exc

    return [
        {
            "id": str(item["id"]),
            "name": str(item.get("name") or "Untitled"),
            "mime_type": str(item.get("mimeType") or ""),
            "modified_time": str(item.get("modifiedTime") or ""),
            "web_view_link": str(item["webViewLink"]) if item.get("webViewLink") else None,
        }
        for item in files
        if isinstance(item, dict) and item.get("id")
    ]


def _is_html_response(content_type: str, body: bytes) -> bool:
    if "text/html" in (content_type or "").lower():
        return True
    head = body[:512].lstrip().lower()
    return head.startswith((b"<!doctype html", b"<html"))


def _parse_content_disposition_filename(header_value: str | None) -> str | None:
    if not header_value:
        return None
    m_ext = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;\r\n]+)", header_value)
    if m_ext:
        candidate = Path(urllib.parse.unquote(m_ext.group(1).strip().strip('"'))).name
        if candidate:
            return candidate
    m_quoted = re.search(r'filename\s*=\s*"([^"]+)"', header_value)
    if m_quoted:
        candidate = Path(m_quoted.group(1).strip()).name
        if candidate:
            return candidate
    m_bare = re.search(r"filename\s*=\s*([^;\r\n]+)", header_value)
    if m_bare:
        candidate = Path(m_bare.group(1).strip().strip('"')).name
        if candidate:
            return candidate
    return None


def _canonical_source_url(file_id: str, kind: Literal["sheets", "drive"]) -> str:
    if kind == "sheets":
        return f"https://docs.google.com/spreadsheets/d/{file_id}/edit"
    return f"https://drive.google.com/file/d/{file_id}/view"


def _download_authenticated(
    file_id: str,
    kind: Literal["sheets", "drive"],
    auth_mode: Literal["oauth", "service_account"],
    cfg: Settings,
) -> dict[str, Any]:
    token = _acquire_access_token(cfg, require_read=True)
    quoted_id = urllib.parse.quote(file_id, safe="")
    meta_url = (
        f"{DRIVE_FILES_URL}/{quoted_id}"
        "?fields=id,name,mimeType,webViewLink&supportsAllDrives=true"
    )
    meta_req = urllib.request.Request(
        meta_url,
        method="GET",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with _open_google_url(meta_req, timeout=30) as resp:
            meta_raw = _read_bounded(resp, max_bytes=1024 * 1024).decode("utf-8")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise GoogleSheetsError(
                404,
                "google_drive_not_found",
                "Google Drive file was not found or is not shared with your connected account.",
            ) from exc
        if exc.code == 403:
            raise GoogleSheetsError(
                403,
                "google_drive_forbidden",
                "Google Drive denied access to this file. Check file permissions or reconnect.",
            ) from exc
        if exc.code == 401:
            raise GoogleSheetsError(
                401,
                "google_not_connected",
                "Google Drive authorization expired. Reconnect in Settings.",
            ) from exc
        raise GoogleSheetsError(
            502,
            "google_drive_download_failed",
            f"Google Drive metadata request failed with HTTP {exc.code}.",
        ) from exc
    except urllib.error.URLError as exc:
        raise GoogleSheetsError(
            502,
            "google_drive_download_failed",
            f"Google Drive connection failed: {exc.reason}",
        ) from exc

    try:
        meta = json.loads(meta_raw)
        if not isinstance(meta, dict):
            raise TypeError("metadata is not an object")
    except (json.JSONDecodeError, TypeError) as exc:
        raise GoogleSheetsError(
            502,
            "google_drive_invalid_response",
            "Google Drive returned an unexpected file metadata payload.",
        ) from exc

    mime_type = str(meta.get("mimeType") or "")
    name = str(meta.get("name") or f"google-sheet-{file_id[:8]}")
    source_url = str(meta.get("webViewLink") or _canonical_source_url(file_id, kind))

    if mime_type == SPREADSHEET_MIME:
        download_url = (
            f"{DRIVE_FILES_URL}/{quoted_id}/export?"
            f"{urllib.parse.urlencode({'mimeType': XLSX_MIME})}"
        )
        filename = name if name.lower().endswith(".xlsx") else f"{name}.xlsx"
    elif mime_type.startswith("application/vnd.google-apps."):
        raise GoogleSheetsError(
            400,
            "unsupported_drive_file",
            (
                f"Unsupported Google Drive file type ({mime_type}). "
                "Please select a Google Sheet, .xlsx, or .csv file."
            ),
        )
    elif mime_type in _IMPORTABLE_BINARY_MIMES or name.lower().endswith(_IMPORTABLE_EXTENSIONS):
        download_url = f"{DRIVE_FILES_URL}/{quoted_id}?alt=media&supportsAllDrives=true"
        if name.lower().endswith(_IMPORTABLE_EXTENSIONS):
            filename = name
        elif mime_type == CSV_MIME:
            filename = f"{name}.csv"
        elif mime_type == XLSM_MIME:
            filename = f"{name}.xlsm"
        else:
            filename = f"{name}.xlsx"
    else:
        raise GoogleSheetsError(
            400,
            "unsupported_drive_file",
            (
                f"Unsupported Google Drive file type ({mime_type or 'unknown'}). "
                "Please select a Google Sheet, .xlsx, or .csv file."
            ),
        )

    dl_req = urllib.request.Request(
        download_url,
        method="GET",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with _open_google_url(dl_req, timeout=30) as resp:
            raw_bytes = _read_bounded(resp)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise GoogleSheetsError(
                404,
                "google_drive_not_found",
                "Google Drive file content could not be found.",
            ) from exc
        if exc.code == 403:
            raise GoogleSheetsError(
                403,
                "google_drive_forbidden",
                "Google Drive denied permission to download this file.",
            ) from exc
        if exc.code == 401:
            raise GoogleSheetsError(
                401,
                "google_not_connected",
                "Google Drive authorization expired. Reconnect in Settings.",
            ) from exc
        raise GoogleSheetsError(
            502,
            "google_drive_download_failed",
            f"Google Drive download failed with HTTP {exc.code}.",
        ) from exc
    except urllib.error.URLError as exc:
        raise GoogleSheetsError(
            502,
            "google_drive_download_failed",
            f"Google Drive connection failed: {exc.reason}",
        ) from exc

    return {
        "bytes": raw_bytes,
        "filename": filename,
        "source_url": source_url,
        "auth_mode": auth_mode,
        "file_id": file_id,
    }


def _fetch_public_download(url: str) -> tuple[bytes, str, str | None]:
    req = urllib.request.Request(
        url,
        method="GET",
        headers={"User-Agent": "BugHive/0.1"},
    )
    with _open_google_url(req, timeout=30) as resp:
        headers = getattr(resp, "headers", None)
        content_type = str(headers.get("Content-Type") or "") if headers is not None else ""
        content_disp = headers.get("Content-Disposition") if headers is not None else None
        raw_bytes = _read_bounded(resp)
    return raw_bytes, content_type, content_disp


def _public_filename(
    file_id: str,
    content_type: str,
    content_disposition: str | None,
) -> str:
    parsed_name = _parse_content_disposition_filename(content_disposition)
    if parsed_name:
        return parsed_name
    ext = ".csv" if "csv" in (content_type or "").lower() else ".xlsx"
    return f"google-sheet-{file_id[:8]}{ext}"


def _download_public(
    file_id: str,
    kind: Literal["sheets", "drive"],
) -> dict[str, Any]:
    quoted_id = urllib.parse.quote(file_id, safe="")
    sheets_url = f"https://docs.google.com/spreadsheets/d/{quoted_id}/export?format=xlsx"
    drive_url = f"https://drive.google.com/uc?export=download&id={quoted_id}"

    if kind == "sheets":
        try:
            raw_bytes, ct, cd = _fetch_public_download(sheets_url)
        except urllib.error.HTTPError as exc:
            if exc.code in {401, 403}:
                raise GoogleSheetsError(403, "google_drive_private", _PRIVATE_FILE_MESSAGE) from exc
            if exc.code == 404:
                raise GoogleSheetsError(
                    404,
                    "google_drive_not_found",
                    "Google Sheet was not found. Check the link and sharing settings.",
                ) from exc
            raise GoogleSheetsError(
                502,
                "google_drive_download_failed",
                f"Google Sheets export returned HTTP {exc.code}.",
            ) from exc
        except urllib.error.URLError as exc:
            raise GoogleSheetsError(
                502,
                "google_drive_download_failed",
                f"Google Drive connection failed: {exc.reason}",
            ) from exc

        if _is_html_response(ct, raw_bytes):
            raise GoogleSheetsError(403, "google_drive_private", _PRIVATE_FILE_MESSAGE)
        return {
            "bytes": raw_bytes,
            "filename": _public_filename(file_id, ct, cd),
            "source_url": _canonical_source_url(file_id, "sheets"),
            "auth_mode": "public_link",
            "file_id": file_id,
        }

    # kind == "drive": try Drive direct download first, then fall back to Sheets export
    first_was_html = False
    first_http_code: int | None = None
    try:
        raw_bytes, ct, cd = _fetch_public_download(drive_url)
        if not _is_html_response(ct, raw_bytes):
            return {
                "bytes": raw_bytes,
                "filename": _public_filename(file_id, ct, cd),
                "source_url": _canonical_source_url(file_id, "drive"),
                "auth_mode": "public_link",
                "file_id": file_id,
            }
        first_was_html = True
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            raise GoogleSheetsError(403, "google_drive_private", _PRIVATE_FILE_MESSAGE) from exc
        if exc.code in {400, 404}:
            first_http_code = exc.code
        else:
            raise GoogleSheetsError(
                502,
                "google_drive_download_failed",
                f"Google Drive returned HTTP {exc.code}.",
            ) from exc
    except urllib.error.URLError as exc:
        raise GoogleSheetsError(
            502,
            "google_drive_download_failed",
            f"Google Drive connection failed: {exc.reason}",
        ) from exc

    # Fallback: bare file IDs or Drive links may actually reference a native Google Sheet
    try:
        raw_bytes, ct, cd = _fetch_public_download(sheets_url)
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403} or first_was_html:
            raise GoogleSheetsError(403, "google_drive_private", _PRIVATE_FILE_MESSAGE) from exc
        if exc.code == 404 or first_http_code == 404:
            raise GoogleSheetsError(
                404,
                "google_drive_not_found",
                "Google Drive file was not found. Check the link and sharing settings.",
            ) from exc
        raise GoogleSheetsError(
            502,
            "google_drive_download_failed",
            f"Google Sheets export returned HTTP {exc.code}.",
        ) from exc
    except urllib.error.URLError as exc:
        raise GoogleSheetsError(
            502,
            "google_drive_download_failed",
            f"Google Drive connection failed: {exc.reason}",
        ) from exc

    if _is_html_response(ct, raw_bytes):
        raise GoogleSheetsError(403, "google_drive_private", _PRIVATE_FILE_MESSAGE)
    return {
        "bytes": raw_bytes,
        "filename": _public_filename(file_id, ct, cd),
        "source_url": _canonical_source_url(file_id, "sheets"),
        "auth_mode": "public_link",
        "file_id": file_id,
    }


def download_drive_spreadsheet(
    url_or_id: str,
    *,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Download a Google Sheet, .xlsx/.xlsm, or .csv from Google Drive (OAuth/SA or public link)."""
    cfg = settings or get_settings()
    file_id, kind, _gid = parse_google_drive_ref(url_or_id)
    status = google_status(cfg)
    if status["connected"] and status["can_import"] and status["mode"] in {
        "oauth",
        "service_account",
    }:
        return _download_authenticated(file_id, kind, status["mode"], cfg)
    return _download_public(file_id, kind)


def _build_multipart_related(
    *,
    metadata: dict[str, Any],
    xlsx_bytes: bytes,
    boundary: str,
) -> bytes:
    meta_json = json.dumps(metadata).encode()
    parts = (
        f"--{boundary}\r\n"
        "Content-Type: application/json; charset=UTF-8\r\n\r\n"
    ).encode()
    parts += meta_json + b"\r\n"
    parts += (
        f"--{boundary}\r\n"
        f"Content-Type: {XLSX_MIME}\r\n\r\n"
    ).encode()
    parts += xlsx_bytes + b"\r\n"
    parts += f"--{boundary}--\r\n".encode()
    return parts


def upload_xlsx_as_google_sheet(
    xlsx_bytes: bytes,
    *,
    title: str,
    settings: Settings | None = None,
) -> dict[str, str]:
    """Upload `.xlsx` bytes to Google Drive and convert into a native Google Sheet."""
    cfg = settings or get_settings()
    token = _acquire_access_token(cfg)

    metadata: dict[str, Any] = {
        "name": title,
        "mimeType": SPREADSHEET_MIME,
    }
    folder_id = cfg.google_drive_folder_id.strip()
    if folder_id:
        metadata["parents"] = [folder_id]

    boundary = f"bughive_{uuid.uuid4().hex}"
    body = _build_multipart_related(metadata=metadata, xlsx_bytes=xlsx_bytes, boundary=boundary)

    req = urllib.request.Request(
        DRIVE_UPLOAD_URL,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/related; boundary={boundary}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise GoogleSheetsError(
            502,
            "google_drive_upload_failed",
            f"Google Drive returned HTTP {exc.code}: {detail}",
        ) from exc
    except urllib.error.URLError as exc:
        raise GoogleSheetsError(
            502,
            "google_drive_upload_failed",
            f"Google Drive connection failed: {exc.reason}",
        ) from exc

    try:
        payload = json.loads(raw)
        spreadsheet_id = str(payload["id"])
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise GoogleSheetsError(
            502,
            "google_drive_invalid_response",
            "Google Drive returned an unexpected response payload.",
        ) from exc

    url = str(
        payload.get("webViewLink")
        or f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit"
    )
    out_title = str(payload.get("name") or title)
    return {
        "spreadsheet_id": spreadsheet_id,
        "url": url,
        "title": out_title,
    }
