"""Spreadsheet import of api_only cases (mode column, auto-detect, API Request JSON)."""

from __future__ import annotations

import csv
import io
import json

from fastapi.testclient import TestClient

from app.signoff.import_sheet import parse_spreadsheet
from tests.test_db_api import client  # noqa: F401  (fixture reuse)

HEADERS = ["Test ID", "Title", "Test Steps", "Expected Result", "Execution Mode", "API Check", "API Request"]
ROWS = [
    ["TC-API-1", "Create order via API", "", "", "API only",
     "POST /api/orders -> 201 status == NEW",
     json.dumps({"headers": {"Authorization": "Bearer {{api_token}}"}, "json_body": {"qty": 1}})],
    ["TC-API-2", "Health (auto-detected)", "", "", "", "GET /health -> 200 status == ok; GET /health secret not exists", ""],
    ["TC-API-3", "Wildcard is not allowed", "", "", "api", "GET /api/* -> 200", ""],
    ["TC-API-4", "Bad request JSON", "", "", "API only", "GET /health -> 200", "{not json"],
    ["TC-UI-1", "UI case keeps API request out", "Open the page", "Page shows", "", "GET /api/me -> 200",
     json.dumps({"json_body": {"x": 1}})],
]


def _csv() -> bytes:
    buf = io.StringIO()
    csv.writer(buf).writerows([HEADERS, *ROWS])
    return buf.getvalue().encode()


def test_parse_api_only_rows() -> None:
    preview = parse_spreadsheet(_csv(), filename="api.csv")
    by_id = {c.test_id: c for c in preview.test_cases}

    first = by_id["TC-API-1"]
    assert first.valid and first.execution_mode == "api_only"
    assert [(c.method, c.path_pattern, c.expected_status) for c in first.api_checks] == [("POST", "/api/orders", 201)]
    assert first.api_checks[0].headers == {"Authorization": "Bearer {{api_token}}"}
    assert first.api_checks[0].json_body == {"qty": 1}

    second = by_id["TC-API-2"]
    assert second.valid and second.execution_mode == "api_only"
    assert [c.operator for c in second.api_checks] == ["equals", "not_exists"]
    assert not by_id["TC-API-3"].valid and any("concrete path" in i for i in by_id["TC-API-3"].issues)
    assert not by_id["TC-API-4"].valid and any("must be JSON" in i for i in by_id["TC-API-4"].issues)

    ui = by_id["TC-UI-1"]
    assert ui.valid and ui.execution_mode == "ui" and ui.api_checks[0].json_body is None
    assert any("API request ignored" in w for w in preview.warnings)


def test_commit_api_only_rows(client: TestClient) -> None:  # noqa: F811
    rid = client.post("/api/runs", json={"title": "Import API", "target_url": "http://localhost:5000",
                                         "pasted_spec": "## REQ-1 Orders\nOrders API.\n"}).json()["id"]
    preview = client.post(f"/api/runs/{rid}/test-cases/import/preview-file",
                          files={"file": ("api.csv", _csv(), "text/csv")}).json()
    payload = [
        {k: c[k] for k in ("test_id", "title", "navigation_goal", "expected_observable_assertion",
                           "execution_mode", "api_checks")} | {"approved": True}
        for c in preview["test_cases"] if c["valid"]
    ]
    res = client.post(f"/api/runs/{rid}/test-cases/import/commit", json={"mode": "replace", "test_cases": payload})
    assert res.status_code == 200, res.text
    saved = {c["test_id"]: c for c in res.json()["test_cases"]}
    assert saved["TC-API-1"]["execution_mode"] == "api_only"
    assert saved["TC-API-1"]["api_checks"][0]["json_body"] == {"qty": 1}
