"""Tests for Sign-Off Summary & Screenshot Evidence .docx and .pdf generators."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from PIL import Image

from app.signoff.documents import (
    _resolve_screenshot,
    render_evidence_docx,
    render_evidence_pdf,
    render_signoff_docx,
    render_signoff_pdf,
)
from app.signoff.generator import compute_signoff_facts


def _make_webp(path: Path, color: str = "teal") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), color).save(path, format="WEBP")


def _synthetic_run_and_report(artifacts_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    run_id = "sit_doc_101"
    shot1 = artifacts_dir / run_id / "runs" / "r1" / "step_01.webp"
    shot2 = artifacts_dir / run_id / "runs" / "r1" / "step_02.webp"
    _make_webp(shot1, "navy")
    _make_webp(shot2, "crimson")

    run: dict[str, Any] = {
        "id": run_id,
        "title": "SwagLabs Doc Verification",
        "target_url": "https://example.test/",
        "requirements": [
            {"req_id": "REQ-LOGIN-01", "title": "User Login", "source": "pasted", "excerpt": "..."},
        ],
        "spec_notes": [
            {
                "kind": "ambiguity",
                "label": "Password rule",
                "detail": "Minimum length not stated in spec <script>alert(1)</script>.",
            }
        ],
        "test_cases": [
            {
                "id": "tc_1",
                "test_id": "HP-01",
                "dimension": "happy_path",
                "title": "Login succeeds for valid user",
                "severity": "medium",
                "persona": "standard_user",
                "preconditions": "On login page",
                "navigation_goal": "Log in and verify inventory page.",
                "expected_observable_assertion": "Inventory page is visible.",
                "source_req_ids": ["REQ-LOGIN-01"],
                "approved": True,
                "review_note": "",
            },
        ],
        "executions": [
            {
                "id": "ex_1",
                "test_case_id": "tc_1",
                "test_id": "HP-01",
                "worker_name": "browser-runner-1",
                "outcome": "bug_detected",
                "failure_reason": None,
                "steps_taken": 2,
                "max_steps": 15,
                "duration_ms": 800.0,
                "evidence_summary": "Error banner shown unexpectedly.",
                "console_errors": ["ReferenceError: cart is not defined"],
                "trajectory": [
                    {
                        "step": 1,
                        "url": "https://example.test/",
                        "action": "fill",
                        "target": "[1] username",
                        "thought": "Type username",
                        "outcome": "in_progress",
                        "screenshot_path": f"artifacts/{run_id}/runs/r1/step_01.webp",
                    },
                    {
                        "step": 2,
                        "url": "https://example.test/inventory",
                        "action": "finish",
                        "target": None,
                        "thought": "Verify error",
                        "outcome": "bug_detected",
                        "screenshot_path": f"artifacts/{run_id}/runs/r1/step_02.webp",
                    },
                ],
                "final_screenshot_path": f"artifacts/{run_id}/runs/r1/step_02.webp",
                "started_at": "2026-04-01T10:00:00+00:00",
                "completed_at": "2026-04-01T10:00:02+00:00",
            }
        ],
    }
    facts = compute_signoff_facts(run)
    report = {
        **facts,
        "executive_summary": [
            "1 medium defect found during login verification.",
            "Core navigation executed end-to-end.",
            "No blocking critical defects detected.",
            "Stakeholder review recommended before release.",
        ],
        "release_recommendation_note": "Conditional Go pending fix of HP-01.",
        "llm_used": False,
        "generated_at": "2026-04-01T10:05:00+00:00",
    }
    return run, report


def test_resolve_screenshot_strict_containment(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    good = artifacts / "sit_1" / "runs" / "r1" / "step_01.webp"
    other = artifacts / "other_run" / "secret.webp"
    txt_inside = artifacts / "sit_1" / "notes.txt"
    _make_webp(good)
    _make_webp(other)
    txt_inside.parent.mkdir(parents=True, exist_ok=True)
    txt_inside.write_text("not an image", encoding="utf-8")

    assert _resolve_screenshot(artifacts, "sit_1", "artifacts/sit_1/runs/r1/step_01.webp") == good.resolve()
    assert _resolve_screenshot(artifacts, "sit_1", "runs/r1/step_01.webp") == good.resolve()
    assert _resolve_screenshot(artifacts, "sit_1", None) is None
    assert _resolve_screenshot(artifacts, "sit_1", "../other_run/secret.webp") is None
    assert _resolve_screenshot(artifacts, "sit_1", "artifacts/other_run/secret.webp") is None
    assert _resolve_screenshot(artifacts, "sit_1", "artifacts/sit_1/../../other_run/secret.webp") is None
    assert _resolve_screenshot(artifacts, "sit_1", "/etc/passwd") is None
    assert _resolve_screenshot(artifacts, "sit_1", "C:\\Windows\\win.ini") is None
    assert _resolve_screenshot(artifacts, "sit_1", "notes.txt") is None
    assert _resolve_screenshot(artifacts, "../sit_1", "runs/r1/step_01.webp") is None


def test_render_signoff_docx(tmp_path: Path) -> None:
    run, report = _synthetic_run_and_report(tmp_path / "artifacts")
    raw = render_signoff_docx(
        run,
        report,
        project_name="SwagLabs Portal",
        project_no="DEMO-101",
        created_by="QA Lead",
    )
    assert raw[:2] == b"PK"

    doc = Document(io.BytesIO(raw))
    all_text = "\n".join(
        [p.text for p in doc.paragraphs]
        + [cell.text for tbl in doc.tables for row in tbl.rows for cell in row.cells]
    )
    assert "SwagLabs Portal" in all_text
    assert "DEMO-101" in all_text
    assert "CONDITIONAL GO" in all_text
    assert "REQ-LOGIN-01" in all_text
    assert "HP-01" in all_text
    assert "Password rule" in all_text
    for role in ("QA Lead", "Engineering Lead", "BA / PO", "Release Manager"):
        assert role in all_text


async def test_render_signoff_pdf(tmp_path: Path) -> None:
    run, report = _synthetic_run_and_report(tmp_path / "artifacts")
    pdf_bytes = await render_signoff_pdf(
        run,
        report,
        project_name="SwagLabs Portal",
        project_no="DEMO-101",
        created_by="QA Lead",
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 2000


async def test_render_signoff_pdf_windows_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, report = _synthetic_run_and_report(tmp_path / "artifacts")

    def _raise_not_implemented() -> Any:
        raise NotImplementedError("SelectorEventLoop does not support subprocess")

    monkeypatch.setattr("app.signoff.documents.async_playwright", _raise_not_implemented)
    pdf_bytes = await render_signoff_pdf(run, report)
    assert pdf_bytes.startswith(b"%PDF-")


def test_render_evidence_docx_all_vs_key_and_missing(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    run, _ = _synthetic_run_and_report(artifacts)

    raw_all = render_evidence_docx(
        run,
        artifacts_dir=artifacts,
        screenshot_mode="all",
        project_no="DEMO-101",
    )
    doc_all = Document(io.BytesIO(raw_all))
    assert len(doc_all.inline_shapes) == 2

    raw_key = render_evidence_docx(
        run,
        artifacts_dir=artifacts,
        screenshot_mode="key",
    )
    doc_key = Document(io.BytesIO(raw_key))
    assert len(doc_key.inline_shapes) == 1

    # Missing / escaped screenshot falls back gracefully without crashing
    run["executions"][0]["final_screenshot_path"] = "../other_run/secret.webp"
    raw_missing = render_evidence_docx(run, artifacts_dir=artifacts, screenshot_mode="key")
    doc_missing = Document(io.BytesIO(raw_missing))
    assert len(doc_missing.inline_shapes) == 0
    assert any("Screenshot unavailable" in p.text for p in doc_missing.paragraphs)


async def test_render_evidence_pdf_all_and_key(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    run, _ = _synthetic_run_and_report(artifacts)

    pdf_all = await render_evidence_pdf(run, artifacts_dir=artifacts, screenshot_mode="all")
    assert pdf_all.startswith(b"%PDF-")

    pdf_key = await render_evidence_pdf(run, artifacts_dir=artifacts, screenshot_mode="key")
    assert pdf_key.startswith(b"%PDF-")
    assert len(pdf_all) > len(pdf_key)
