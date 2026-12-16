"""API access guard: Host check (DNS rebinding), Origin check (CSRF) and optional bearer token.

Loopback hosts work without a token unless BUGHIVE_API_TOKEN is set. Hosts listed in
BUGHIVE_EXTRA_ORIGINS (e.g. a tunnel) are refused until a token is configured.
"""

from __future__ import annotations

import secrets
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import Settings

LOCAL_ORIGINS = ("http://localhost:3000", "http://127.0.0.1:3000")
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
# Google redirects the browser here, so no header can be sent; the one-time OAuth `state` protects it.
_TOKEN_EXEMPT_PATHS = frozenset({"/api/google/callback"})


def _hostname(netloc: str) -> str:
    if any(c in netloc for c in "@/?#\\"):  # never valid in a Host header
        return ""
    try:
        return (urlsplit(f"//{netloc}").hostname or "").lower()
    except ValueError:
        return ""


class AccessGuardMiddleware:
    """Pure ASGI middleware, so SSE streams pass through unbuffered."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.token = settings.bughive_api_token.get_secret_value().encode()
        self.origins = {o.lower() for o in (*LOCAL_ORIGINS, *settings.extra_origins)}
        self.extra_hosts = {_hostname(urlsplit(o).netloc) for o in settings.extra_origins} - {""}

    def _deny(self, scope: Scope) -> JSONResponse | None:
        headers = Headers(scope=scope)
        host = headers.get("host", "").lower()
        name = _hostname(host)
        if name not in _LOOPBACK_HOSTS:
            if name not in self.extra_hosts:
                return JSONResponse({"detail": "Host not allowed."}, status_code=403)
            if not self.token:
                return JSONResponse(
                    {"detail": "Set BUGHIVE_API_TOKEN to use BugHive from a non-local address."},
                    status_code=403,
                )

        origin = headers.get("origin")
        if origin is not None:
            same_origin = origin.lower() in {f"http://{host}", f"https://{host}"}
            if not same_origin and origin.lower() not in self.origins:
                return JSONResponse({"detail": "Origin not allowed."}, status_code=403)

        if self.token and scope["path"] not in _TOKEN_EXEMPT_PATHS:
            scheme, _, given = headers.get("authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not secrets.compare_digest(
                given.strip().encode(), self.token
            ):
                # The UI keys on this header: Google endpoints also answer 401 for other reasons.
                return JSONResponse(
                    {"detail": "Missing or wrong API token."},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (denied := self._deny(scope)) is not None:
            await denied(scope, receive, send)
            return
        await self.app(scope, receive, send)
