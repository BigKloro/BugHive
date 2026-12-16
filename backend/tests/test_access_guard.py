"""Host / Origin / bearer-token guard in front of the API."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.access import AccessGuardMiddleware
from app.core.config import Settings
from app.main import app as real_app

TOKEN = "t" * 32
TUNNEL = "https://api-demo.example"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _client(base_url: str = "http://localhost:8000", **cfg: str) -> TestClient:
    app = FastAPI()
    app.add_middleware(AccessGuardMiddleware, settings=Settings(_env_file=None, **cfg))

    @app.api_route("/x", methods=["GET", "POST"])
    def x() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/google/callback")
    def callback() -> dict[str, bool]:
        return {"ok": True}

    return TestClient(app, base_url=base_url)


@pytest.mark.parametrize("base", ["http://localhost:8000", "http://127.0.0.1:8000", "http://[::1]:8000"])
def test_loopback_works_without_token(base: str) -> None:
    assert _client(base).get("/x").status_code == 200


@pytest.mark.parametrize("host", ["evil.example:8000", "localhost.evil.example", "evil.example@localhost:x", ""])
def test_foreign_host_rejected(host: str) -> None:
    assert _client().get("/x", headers={"host": host}).status_code == 403


@pytest.mark.parametrize(
    ("origin", "status"),
    [
        ("http://localhost:3000", 200),
        ("http://localhost:8000", 200),  # same origin, e.g. /docs
        ("http://localhost:9999", 403),
        ("https://evil.example", 403),
        ("null", 403),
    ],
)
def test_origin_check(origin: str, status: int) -> None:
    assert _client().post("/x", headers={"origin": origin}).status_code == status


def test_extra_origin_host_needs_a_configured_token() -> None:
    assert _client(TUNNEL, bughive_extra_origins=TUNNEL).get("/x").status_code == 403
    c = _client(TUNNEL, bughive_extra_origins=TUNNEL, bughive_api_token=TOKEN)
    assert c.get("/x").status_code == 401
    assert c.get("/x", headers=AUTH).status_code == 200


@pytest.mark.parametrize("value", ["", TOKEN, "Bearer", "Bearer wrong", f"Basic {TOKEN}", f"Bearer {TOKEN}x"])
def test_token_required_on_loopback_too(value: str) -> None:
    res = _client(bughive_api_token=TOKEN).get("/x", headers={"Authorization": value})
    assert res.status_code == 401
    assert res.headers["www-authenticate"] == "Bearer"


def test_oauth_callback_is_token_exempt_but_host_checked() -> None:
    c = _client(bughive_api_token=TOKEN)
    assert c.get("/api/google/callback").status_code == 200
    assert c.get("/api/google/callback", headers={"host": "evil.example"}).status_code == 403


def test_short_token_rejected_without_leaking_it() -> None:
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None, bughive_api_token="short-secret")
    assert "short-secret" not in str(exc.value)


def test_real_app_is_guarded_and_answers_preflight() -> None:
    c = TestClient(real_app, base_url="http://localhost:8000")  # no lifespan: guard runs first
    assert c.get("/api/providers").status_code == 200
    assert c.get("/api/providers", headers={"host": "evil.example"}).status_code == 403
    pre = c.options(
        "/api/runs",
        headers={
            "origin": "http://localhost:3000",
            "access-control-request-method": "GET",
            "access-control-request-headers": "authorization",
        },
    )
    assert pre.status_code == 200
    assert "authorization" in pre.headers["access-control-allow-headers"].lower()
