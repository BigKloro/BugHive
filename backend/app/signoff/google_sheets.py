"""Google Drive / Google Sheets upload & OAuth 2.0 integration (stdlib urllib + google-auth)."""

from __future__ import annotations

import json
import urllib.error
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
GOOGLE_SCOPES = ["https://www.googleapis.com/auth/drive.file"]
OAUTH_REDIRECT_URI = "http://localhost:8000/api/google/callback"
SPREADSHEET_MIME = "application/vnd.google-apps.spreadsheet"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class GoogleSheetsError(Exception):
    """Structured error raised by Google OAuth / Drive upload operations."""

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


def _detect_mode(settings: Settings) -> tuple[Literal["service_account", "oauth"] | None, Path | None]:
    sa_path = _resolve_optional_file(settings.google_service_account_file, settings)
    if sa_path is not None:
        return "service_account", sa_path
    oauth_path = _resolve_optional_file(settings.google_oauth_client_secrets, settings)
    if oauth_path is not None:
        return "oauth", oauth_path
    return None, None


def google_status(settings: Settings | None = None) -> dict[str, Any]:
    """Return current Google Sheets integration status without making network calls."""
    cfg = settings or get_settings()
    mode, _ = _detect_mode(cfg)
    if mode == "service_account":
        return {"configured": True, "connected": True, "mode": "service_account"}
    if mode == "oauth":
        connected = cfg.resolved_google_token_path.is_file()
        return {"configured": True, "connected": connected, "mode": "oauth"}
    return {"configured": False, "connected": False, "mode": None}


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


def _acquire_access_token(cfg: Settings) -> str:
    mode, cred_path = _detect_mode(cfg)
    if mode is None or cred_path is None:
        raise GoogleSheetsError(
            501,
            "google_not_configured",
            "Google Sheets is not configured. Set GOOGLE_OAUTH_CLIENT_SECRETS or GOOGLE_SERVICE_ACCOUNT_FILE.",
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
            raise GoogleSheetsError(502, "google_auth_failed", "Service account produced no access token.")
        return str(creds.token)

    token_path = cfg.resolved_google_token_path
    if not token_path.is_file():
        raise GoogleSheetsError(
            401,
            "google_not_connected",
            "Google Drive is not connected. Authorize in Settings first.",
        )
    try:
        oauth_creds = Credentials.from_authorized_user_file(str(token_path), scopes=GOOGLE_SCOPES)
    except Exception as exc:
        raise GoogleSheetsError(
            401,
            "google_not_connected",
            f"Stored Google OAuth token is invalid: {exc}",
        ) from exc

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

    boundary = f"qa_copilot_{uuid.uuid4().hex}"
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
