"""Async SQLite persistence for SIT Runs, Test Cases, Browser Executions, and Sign-Offs."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from app.browser.playbook import normalize_note_key, sanitize_site_note
from app.core.config import get_settings


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sit_runs (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    target_url TEXT NOT NULL,
    preset TEXT NOT NULL DEFAULT 'custom',
    extra_allowed_hosts_json TEXT NOT NULL DEFAULT '[]',
    pasted_spec TEXT NOT NULL DEFAULT '',
    use_rag INTEGER NOT NULL DEFAULT 0,
    feature_query TEXT NOT NULL DEFAULT '',
    persona TEXT NOT NULL DEFAULT 'standard_user',
    model_pairing_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    requirements_json TEXT NOT NULL DEFAULT '[]',
    spec_notes_json TEXT NOT NULL DEFAULT '[]',
    swarm_events_json TEXT NOT NULL DEFAULT '[]',
    signoff_json TEXT,
    flow_analysis_json TEXT,
    token_usage_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS test_cases (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    test_id TEXT NOT NULL,
    dimension TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'high',
    persona TEXT NOT NULL DEFAULT 'standard_user',
    preconditions TEXT NOT NULL DEFAULT '',
    navigation_goal TEXT NOT NULL DEFAULT '',
    expected_observable_assertion TEXT NOT NULL DEFAULT '',
    source_req_ids_json TEXT NOT NULL DEFAULT '[]',
    approved INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    review_note TEXT NOT NULL DEFAULT '',
    execution_mode TEXT NOT NULL DEFAULT 'ui',
    db_checks_json TEXT NOT NULL DEFAULT '[]',
    api_checks_json TEXT NOT NULL DEFAULT '[]',
    FOREIGN KEY(run_id) REFERENCES sit_runs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS test_executions (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    test_case_id TEXT NOT NULL,
    test_id TEXT NOT NULL,
    worker_name TEXT NOT NULL DEFAULT 'browser-runner-1',
    outcome TEXT NOT NULL DEFAULT 'pending',
    failure_reason TEXT,
    steps_taken INTEGER NOT NULL DEFAULT 0,
    max_steps INTEGER NOT NULL DEFAULT 15,
    duration_ms REAL NOT NULL DEFAULT 0.0,
    evidence_summary TEXT NOT NULL DEFAULT '',
    console_errors_json TEXT NOT NULL DEFAULT '[]',
    trajectory_json TEXT NOT NULL DEFAULT '[]',
    final_screenshot_path TEXT,
    deviation_notes_json TEXT NOT NULL DEFAULT '[]',
    network_summary_json TEXT NOT NULL DEFAULT '[]',
    blocker_action_needed TEXT,
    db_check_results_json TEXT NOT NULL DEFAULT '[]',
    api_logs_json TEXT NOT NULL DEFAULT '[]',
    api_check_results_json TEXT NOT NULL DEFAULT '[]',
    captured_vars_json TEXT NOT NULL DEFAULT '{}',
    token_usage_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY(run_id) REFERENCES sit_runs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS site_memory (
    origin TEXT NOT NULL,
    note_key TEXT NOT NULL,
    note TEXT NOT NULL,
    hits INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (origin, note_key)
);
"""


class SitDatabase:
    """Thin async SQLite repository for SIT workflow state (never stores raw passwords)."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or get_settings().resolved_sqlite_db_path

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("PRAGMA foreign_keys = ON;")
            await db.executescript(_SCHEMA_SQL)
            cur = await db.execute("PRAGMA table_info(sit_runs);")
            cols = {row[1] for row in await cur.fetchall()}
            if "spec_notes_json" not in cols:
                await db.execute(
                    "ALTER TABLE sit_runs ADD COLUMN spec_notes_json TEXT NOT NULL DEFAULT '[]';"
                )
            if "flow_analysis_json" not in cols:
                await db.execute(
                    "ALTER TABLE sit_runs ADD COLUMN flow_analysis_json TEXT;"
                )
            if "token_usage_json" not in cols:
                await db.execute(
                    "ALTER TABLE sit_runs ADD COLUMN token_usage_json TEXT NOT NULL DEFAULT '{}';"
                )
            tc_cur = await db.execute("PRAGMA table_info(test_cases);")
            tc_cols = {row[1] for row in await tc_cur.fetchall()}
            if "category" not in tc_cols:
                await db.execute(
                    "ALTER TABLE test_cases ADD COLUMN category TEXT NOT NULL DEFAULT '';"
                )
            if "execution_mode" not in tc_cols:
                await db.execute(
                    "ALTER TABLE test_cases ADD COLUMN execution_mode TEXT NOT NULL DEFAULT 'ui';"
                )
            if "db_checks_json" not in tc_cols:
                await db.execute(
                    "ALTER TABLE test_cases ADD COLUMN db_checks_json TEXT NOT NULL DEFAULT '[]';"
                )
            if "api_checks_json" not in tc_cols:
                await db.execute(
                    "ALTER TABLE test_cases ADD COLUMN api_checks_json TEXT NOT NULL DEFAULT '[]';"
                )
            ex_cur = await db.execute("PRAGMA table_info(test_executions);")
            ex_cols = {row[1] for row in await ex_cur.fetchall()}
            if "deviation_notes_json" not in ex_cols:
                await db.execute(
                    "ALTER TABLE test_executions ADD COLUMN deviation_notes_json TEXT NOT NULL DEFAULT '[]';"
                )
            if "network_summary_json" not in ex_cols:
                await db.execute(
                    "ALTER TABLE test_executions ADD COLUMN network_summary_json TEXT NOT NULL DEFAULT '[]';"
                )
            if "blocker_action_needed" not in ex_cols:
                await db.execute(
                    "ALTER TABLE test_executions ADD COLUMN blocker_action_needed TEXT;"
                )
            if "db_check_results_json" not in ex_cols:
                await db.execute(
                    "ALTER TABLE test_executions "
                    "ADD COLUMN db_check_results_json TEXT NOT NULL DEFAULT '[]';"
                )
            if "api_logs_json" not in ex_cols:
                await db.execute(
                    "ALTER TABLE test_executions "
                    "ADD COLUMN api_logs_json TEXT NOT NULL DEFAULT '[]';"
                )
            if "api_check_results_json" not in ex_cols:
                await db.execute(
                    "ALTER TABLE test_executions "
                    "ADD COLUMN api_check_results_json TEXT NOT NULL DEFAULT '[]';"
                )
            if "captured_vars_json" not in ex_cols:
                await db.execute(
                    "ALTER TABLE test_executions "
                    "ADD COLUMN captured_vars_json TEXT NOT NULL DEFAULT '{}';"
                )
            if "token_usage_json" not in ex_cols:
                await db.execute(
                    "ALTER TABLE test_executions "
                    "ADD COLUMN token_usage_json TEXT NOT NULL DEFAULT '{}';"
                )
            await db.commit()

    async def list_runs(self) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT r.id, r.title, r.target_url, r.preset, r.status,
                       r.model_pairing_json, r.signoff_json, r.created_at, r.updated_at,
                       (SELECT COUNT(*) FROM test_cases tc WHERE tc.run_id = r.id) AS test_case_count,
                       (SELECT COUNT(*) FROM test_executions te WHERE te.run_id = r.id AND te.outcome = 'test_passed') AS passed_count,
                       (SELECT COUNT(*) FROM test_executions te WHERE te.run_id = r.id AND te.outcome = 'bug_detected') AS failed_count,
                       (SELECT COUNT(*) FROM test_executions te WHERE te.run_id = r.id AND te.outcome = 'agent_blocked') AS blocked_count
                FROM sit_runs r
                ORDER BY r.updated_at DESC
                """
            )
            rows = await cursor.fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                signoff = json.loads(row["signoff_json"]) if row["signoff_json"] else None
                out.append(
                    {
                        "id": row["id"],
                        "title": row["title"],
                        "target_url": row["target_url"],
                        "preset": row["preset"],
                        "status": row["status"],
                        "model_pairing": json.loads(row["model_pairing_json"]),
                        "verdict": signoff.get("verdict") if signoff else None,
                        "test_case_count": int(row["test_case_count"]),
                        "passed_count": int(row["passed_count"]),
                        "failed_count": int(row["failed_count"]),
                        "blocked_count": int(row["blocked_count"]),
                        "created_at": row["created_at"],
                        "updated_at": row["updated_at"],
                    }
                )
            return out

    async def create_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        run_id = f"sit_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO sit_runs (
                    id, title, target_url, preset, extra_allowed_hosts_json,
                    pasted_spec, use_rag, feature_query, persona,
                    model_pairing_json, status, requirements_json, spec_notes_json,
                    swarm_events_json, signoff_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', '[]', ?, '[]', NULL, ?, ?)
                """,
                (
                    run_id,
                    payload["title"],
                    payload["target_url"],
                    payload.get("preset", "custom"),
                    json.dumps(payload.get("extra_allowed_hosts", [])),
                    payload.get("pasted_spec", ""),
                    1 if payload.get("use_rag", False) else 0,
                    payload.get("feature_query", ""),
                    payload.get("persona", "standard_user"),
                    json.dumps(payload["model_pairing"]),
                    json.dumps(payload.get("spec_notes", [])),
                    now,
                    now,
                ),
            )
            await db.commit()
        run = await self.get_run(run_id)
        assert run is not None
        return run

    async def update_run_fields(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = _now_iso()
        col_map = {
            "title": ("title", lambda v: v),
            "target_url": ("target_url", lambda v: v),
            "preset": ("preset", lambda v: v),
            "extra_allowed_hosts": ("extra_allowed_hosts_json", json.dumps),
            "pasted_spec": ("pasted_spec", lambda v: v),
            "use_rag": ("use_rag", lambda v: 1 if v else 0),
            "feature_query": ("feature_query", lambda v: v),
            "persona": ("persona", lambda v: v),
            "model_pairing": ("model_pairing_json", json.dumps),
            "status": ("status", lambda v: v),
            "requirements": ("requirements_json", json.dumps),
            "spec_notes": ("spec_notes_json", json.dumps),
            "swarm_events": ("swarm_events_json", json.dumps),
            "signoff": ("signoff_json", lambda v: json.dumps(v) if v is not None else None),
            "flow_analysis": ("flow_analysis_json", lambda v: json.dumps(v) if v is not None else None),
            "token_usage": ("token_usage_json", lambda v: json.dumps(v or {})),
            "updated_at": ("updated_at", lambda v: v),
        }
        assignments: list[str] = []
        values: list[Any] = []
        for key, value in fields.items():
            if key not in col_map:
                continue
            col, transform = col_map[key]
            assignments.append(f"{col} = ?")
            values.append(transform(value))
        if not assignments:
            return
        values.append(run_id)
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                f"UPDATE sit_runs SET {', '.join(assignments)} WHERE id = ?",
                values,
            )
            await db.commit()

    async def delete_run(self, run_id: str) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("PRAGMA foreign_keys = ON;")
            cursor = await db.execute("DELETE FROM sit_runs WHERE id = ?", (run_id,))
            await db.commit()
            return cursor.rowcount > 0

    async def replace_test_cases(self, run_id: str, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM test_cases WHERE run_id = ?", (run_id,))
            for idx, tc in enumerate(cases):
                case_id = tc.get("id") or f"tc_{uuid.uuid4().hex[:10]}"
                await db.execute(
                    """
                    INSERT INTO test_cases (
                        id, run_id, test_id, dimension, category, title, severity, persona,
                        preconditions, navigation_goal, expected_observable_assertion,
                        source_req_ids_json, approved, sort_order, review_note,
                        execution_mode, db_checks_json, api_checks_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        case_id,
                        run_id,
                        tc["test_id"],
                        tc["dimension"],
                        tc.get("category") or "",
                        tc["title"],
                        tc.get("severity", "high"),
                        tc.get("persona", "standard_user"),
                        tc.get("preconditions", ""),
                        tc.get("navigation_goal", ""),
                        tc.get("expected_observable_assertion", ""),
                        json.dumps(tc.get("source_req_ids", [])),
                        1 if tc.get("approved", True) else 0,
                        idx,
                        tc.get("review_note", ""),
                        tc.get("execution_mode") or "ui",
                        json.dumps(tc.get("db_checks") or []),
                        json.dumps(tc.get("api_checks") or []),
                    ),
                )
            await db.execute(
                "UPDATE sit_runs SET updated_at = ? WHERE id = ?",
                (_now_iso(), run_id),
            )
            await db.commit()
        run = await self.get_run(run_id)
        return run["test_cases"] if run else []

    async def update_single_test_case(
        self, run_id: str, case_id: str, fields: dict[str, Any]
    ) -> bool:
        col_map = {
            "test_id": ("test_id", lambda v: v),
            "dimension": ("dimension", lambda v: v),
            "category": ("category", lambda v: v or ""),
            "title": ("title", lambda v: v),
            "severity": ("severity", lambda v: v),
            "persona": ("persona", lambda v: v),
            "preconditions": ("preconditions", lambda v: v),
            "navigation_goal": ("navigation_goal", lambda v: v),
            "expected_observable_assertion": ("expected_observable_assertion", lambda v: v),
            "source_req_ids": ("source_req_ids_json", json.dumps),
            "approved": ("approved", lambda v: 1 if v else 0),
            "review_note": ("review_note", lambda v: v),
            "execution_mode": ("execution_mode", lambda v: v or "ui"),
            "db_checks": ("db_checks_json", lambda v: json.dumps(v or [])),
            "api_checks": ("api_checks_json", lambda v: json.dumps(v or [])),
        }
        assignments: list[str] = []
        values: list[Any] = []
        for key, value in fields.items():
            if key not in col_map:
                continue
            col, transform = col_map[key]
            assignments.append(f"{col} = ?")
            values.append(transform(value))
        if not assignments:
            return False
        values.extend([run_id, case_id])
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                f"UPDATE test_cases SET {', '.join(assignments)} WHERE run_id = ? AND id = ?",
                values,
            )
            if cursor.rowcount == 0:
                await db.commit()
                return False
            await db.execute(
                "UPDATE sit_runs SET updated_at = ? WHERE id = ?",
                (_now_iso(), run_id),
            )
            await db.commit()
            return True

    async def clear_executions(self, run_id: str, test_case_ids: list[str] | None = None) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            if test_case_ids:
                placeholders = ",".join("?" for _ in test_case_ids)
                await db.execute(
                    f"DELETE FROM test_executions WHERE run_id = ? AND test_case_id IN ({placeholders})",
                    [run_id, *test_case_ids],
                )
            else:
                await db.execute("DELETE FROM test_executions WHERE run_id = ?", (run_id,))
            await db.commit()

    async def save_execution(self, run_id: str, execution: dict[str, Any]) -> None:
        exec_id = execution.get("id") or f"exec_{uuid.uuid4().hex[:10]}"
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "DELETE FROM test_executions WHERE run_id = ? AND test_case_id = ?",
                (run_id, execution["test_case_id"]),
            )
            await db.execute(
                """
                INSERT INTO test_executions (
                    id, run_id, test_case_id, test_id, worker_name, outcome,
                    failure_reason, steps_taken, max_steps, duration_ms,
                    evidence_summary, console_errors_json, trajectory_json,
                    final_screenshot_path, deviation_notes_json, network_summary_json,
                    blocker_action_needed, db_check_results_json, api_logs_json,
                    api_check_results_json, captured_vars_json, token_usage_json, started_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    exec_id,
                    run_id,
                    execution["test_case_id"],
                    execution["test_id"],
                    execution.get("worker_name", "browser-runner-1"),
                    execution["outcome"],
                    execution.get("failure_reason"),
                    int(execution.get("steps_taken", 0)),
                    int(execution.get("max_steps", 15)),
                    float(execution.get("duration_ms", 0.0)),
                    execution.get("evidence_summary", ""),
                    json.dumps(execution.get("console_errors", [])),
                    json.dumps(execution.get("trajectory", [])),
                    execution.get("final_screenshot_path"),
                    json.dumps(execution.get("deviation_notes", [])),
                    json.dumps(execution.get("network_summary", [])),
                    execution.get("blocker_action_needed"),
                    json.dumps(execution.get("db_check_results") or []),
                    json.dumps(execution.get("api_logs") or []),
                    json.dumps(execution.get("api_check_results") or []),
                    json.dumps(execution.get("captured_vars") or {}),
                    json.dumps(execution.get("token_usage") or {}),
                    execution.get("started_at") or _now_iso(),
                    execution.get("completed_at") or _now_iso(),
                ),
            )
            await db.execute(
                "UPDATE sit_runs SET updated_at = ? WHERE id = ?",
                (_now_iso(), run_id),
            )
            await db.commit()

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM sit_runs WHERE id = ?", (run_id,))
            row = await cur.fetchone()
            if row is None:
                return None

            tc_cur = await db.execute(
                "SELECT * FROM test_cases WHERE run_id = ? ORDER BY sort_order ASC, test_id ASC",
                (run_id,),
            )
            tc_rows = await tc_cur.fetchall()

            ex_cur = await db.execute(
                "SELECT * FROM test_executions WHERE run_id = ? ORDER BY started_at ASC",
                (run_id,),
            )
            ex_rows = await ex_cur.fetchall()

            return {
                "id": row["id"],
                "title": row["title"],
                "target_url": row["target_url"],
                "preset": row["preset"],
                "extra_allowed_hosts": json.loads(row["extra_allowed_hosts_json"]),
                "pasted_spec": row["pasted_spec"],
                "use_rag": bool(row["use_rag"]),
                "feature_query": row["feature_query"],
                "persona": row["persona"],
                "model_pairing": json.loads(row["model_pairing_json"]),
                "status": row["status"],
                "requirements": json.loads(row["requirements_json"]),
                "spec_notes": json.loads(row["spec_notes_json"]),
                "swarm_events": json.loads(row["swarm_events_json"]),
                "signoff": json.loads(row["signoff_json"]) if row["signoff_json"] else None,
                "flow_analysis": (
                    json.loads(row["flow_analysis_json"]) if row["flow_analysis_json"] else None
                ),
                "token_usage": json.loads(row["token_usage_json"] or "{}"),
                "test_cases": [
                    {
                        "id": t["id"],
                        "test_id": t["test_id"],
                        "dimension": t["dimension"],
                        "category": t["category"] or "",
                        "title": t["title"],
                        "severity": t["severity"],
                        "persona": t["persona"],
                        "preconditions": t["preconditions"],
                        "navigation_goal": t["navigation_goal"],
                        "expected_observable_assertion": t["expected_observable_assertion"],
                        "source_req_ids": json.loads(t["source_req_ids_json"]),
                        "approved": bool(t["approved"]),
                        "review_note": t["review_note"],
                        "execution_mode": t["execution_mode"] or "ui",
                        "db_checks": json.loads(t["db_checks_json"]) if t["db_checks_json"] else [],
                        "api_checks": json.loads(t["api_checks_json"]) if t["api_checks_json"] else [],
                    }
                    for t in tc_rows
                ],
                "executions": [
                    {
                        "id": e["id"],
                        "test_case_id": e["test_case_id"],
                        "test_id": e["test_id"],
                        "worker_name": e["worker_name"],
                        "outcome": e["outcome"],
                        "failure_reason": e["failure_reason"],
                        "steps_taken": int(e["steps_taken"]),
                        "max_steps": int(e["max_steps"]),
                        "duration_ms": float(e["duration_ms"]),
                        "evidence_summary": e["evidence_summary"],
                        "console_errors": json.loads(e["console_errors_json"]),
                        "trajectory": json.loads(e["trajectory_json"]),
                        "final_screenshot_path": e["final_screenshot_path"],
                        "deviation_notes": json.loads(e["deviation_notes_json"]),
                        "network_summary": json.loads(e["network_summary_json"]),
                        "blocker_action_needed": e["blocker_action_needed"],
                        "db_check_results": (
                            json.loads(e["db_check_results_json"])
                            if e["db_check_results_json"]
                            else []
                        ),
                        "api_logs": json.loads(e["api_logs_json"]) if e["api_logs_json"] else [],
                        "api_check_results": (
                            json.loads(e["api_check_results_json"])
                            if e["api_check_results_json"]
                            else []
                        ),
                        "captured_vars": json.loads(e["captured_vars_json"] or "{}"),
                        "token_usage": json.loads(e["token_usage_json"] or "{}"),
                        "started_at": e["started_at"],
                        "completed_at": e["completed_at"],
                    }
                    for e in ex_rows
                ],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }

    async def list_site_memory(self, origin: str | None = None) -> list[dict[str, Any]]:
        """Return persisted site memory notes, optionally filtered to a single origin."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            if origin:
                cur = await db.execute(
                    """
                    SELECT origin, note_key, note, hits, updated_at
                    FROM site_memory
                    WHERE origin = ?
                    ORDER BY updated_at DESC, hits DESC
                    """,
                    (origin,),
                )
            else:
                cur = await db.execute(
                    """
                    SELECT origin, note_key, note, hits, updated_at
                    FROM site_memory
                    ORDER BY origin ASC, updated_at DESC, hits DESC
                    """
                )
            rows = await cur.fetchall()
            return [
                {
                    "origin": row["origin"],
                    "note_key": row["note_key"],
                    "note": row["note"],
                    "hits": int(row["hits"]),
                    "updated_at": row["updated_at"],
                }
                for row in rows
            ]

    async def upsert_site_memory(
        self,
        origin: str,
        notes: Iterable[str],
        *,
        max_per_origin: int = 12,
    ) -> int:
        """Persist sanitized site memory notes for an origin, capping per-origin rows."""
        if not origin:
            return 0
        now = _now_iso()
        upserted = 0
        async with aiosqlite.connect(self.db_path) as db:
            for raw in notes:
                clean = sanitize_site_note(raw)
                if not clean:
                    continue
                key = normalize_note_key(clean)
                if not key:
                    continue
                await db.execute(
                    """
                    INSERT INTO site_memory (origin, note_key, note, hits, updated_at)
                    VALUES (?, ?, ?, 1, ?)
                    ON CONFLICT(origin, note_key) DO UPDATE SET
                        note = excluded.note,
                        hits = site_memory.hits + 1,
                        updated_at = excluded.updated_at
                    """,
                    (origin, key, clean, now),
                )
                upserted += 1

            await db.execute(
                """
                DELETE FROM site_memory
                WHERE origin = ? AND note_key NOT IN (
                    SELECT note_key FROM site_memory
                    WHERE origin = ?
                    ORDER BY updated_at DESC, hits DESC
                    LIMIT ?
                )
                """,
                (origin, origin, max(1, int(max_per_origin))),
            )
            await db.commit()
        return upserted

    async def clear_site_memory(self, origin: str | None = None) -> int:
        """Delete site memory rows for one origin or all origins."""
        async with aiosqlite.connect(self.db_path) as db:
            if origin:
                cur = await db.execute("DELETE FROM site_memory WHERE origin = ?", (origin,))
            else:
                cur = await db.execute("DELETE FROM site_memory")
            await db.commit()
            return cur.rowcount
