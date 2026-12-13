"""Compile labeled trajectories and preference pairs from live benchmark runs.

Scans `artifacts/benchmarks/*/trajectories.jsonl` + `results.json` and writes:
- `artifacts/benchmarks/learning_dataset/trajectories.jsonl`
- `artifacts/benchmarks/learning_dataset/preference_pairs.jsonl`
- `artifacts/benchmarks/learning_dataset/manifest.json`
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.browser.guardrails import mask_sensitive_text
from app.core.config import get_settings


def _sanitize_record(
    rec: dict[str, Any],
    *,
    run_id: str,
    meta: dict[str, Any],
) -> dict[str, Any]:
    correct = bool(rec.get("correct"))
    trajectory = []
    for step in rec.get("trajectory", []):
        cleaned = dict(step)
        if cleaned.get("thought"):
            cleaned["thought"] = mask_sensitive_text(str(cleaned["thought"]))
        if cleaned.get("target"):
            cleaned["target"] = mask_sensitive_text(str(cleaned["target"]))
        if cleaned.get("warning"):
            cleaned["warning"] = mask_sensitive_text(str(cleaned["warning"]))
        trajectory.append(cleaned)

    return {
        "benchmark_run_id": run_id,
        "provider": meta.get("provider", ""),
        "browser_model": meta.get("browser_model", ""),
        "label": "positive" if correct else "negative",
        "correct": correct,
        "app": str(rec.get("app", "")),
        "test_id": str(rec.get("test_id", "")),
        "title": str(rec.get("title", "")),
        "persona": str(rec.get("persona", "")),
        "expected_outcome": str(rec.get("expected_outcome", "")),
        "actual_outcome": str(rec.get("actual_outcome", "")),
        "failure_reason": rec.get("failure_reason"),
        "steps_taken": int(rec.get("steps_taken", 0)),
        "max_steps": int(rec.get("max_steps", 15)),
        "duration_ms": float(rec.get("duration_ms", 0.0)),
        "evidence_summary": mask_sensitive_text(str(rec.get("evidence_summary", ""))),
        "deviation_notes": [
            mask_sensitive_text(str(d)) for d in (rec.get("deviation_notes") or [])
        ],
        "blocker_action_needed": rec.get("blocker_action_needed"),
        "trajectory": trajectory,
    }


def export_learning_dataset(benchmarks_dir: Path | None = None) -> dict[str, Any]:
    """Compile all live benchmark trajectories into `learning_dataset/`."""
    base = benchmarks_dir or (get_settings().artifacts_dir / "benchmarks")
    out_dir = base / "learning_dataset"
    out_dir.mkdir(parents=True, exist_ok=True)

    seen_keys: set[tuple[str, str]] = set()
    records: list[dict[str, Any]] = []
    source_runs: list[str] = []

    for run_dir in sorted(base.iterdir()) if base.exists() else []:
        if not run_dir.is_dir() or run_dir.name == "learning_dataset":
            continue
        traj_path = run_dir / "trajectories.jsonl"
        if not traj_path.is_file():
            continue

        meta: dict[str, Any] = {}
        results_path = run_dir / "results.json"
        if results_path.is_file():
            meta = json.loads(results_path.read_text(encoding="utf-8"))

        run_id = run_dir.name
        added_from_run = False
        for line in traj_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            raw = json.loads(line)
            tid = str(raw.get("test_id", ""))
            key = (run_id, tid)
            if not tid or key in seen_keys:
                continue
            seen_keys.add(key)
            records.append(_sanitize_record(raw, run_id=run_id, meta=meta))
            added_from_run = True
        if added_from_run:
            source_runs.append(run_id)

    # Build matched (chosen, rejected) preference pairs for test_ids that have both labels
    by_test: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        by_test.setdefault(rec["test_id"], []).append(rec)

    pairs: list[dict[str, Any]] = []
    for tid, group in sorted(by_test.items()):
        positives = [r for r in group if r["label"] == "positive"]
        negatives = [r for r in group if r["label"] == "negative"]
        if not positives or not negatives:
            continue
        # Pair each negative trajectory with the latest positive trajectory for that test_id
        chosen = positives[-1]
        for rejected in negatives:
            pairs.append(
                {
                    "test_id": tid,
                    "app": chosen["app"],
                    "title": chosen["title"],
                    "persona": chosen["persona"],
                    "expected_outcome": chosen["expected_outcome"],
                    "chosen_run_id": chosen["benchmark_run_id"],
                    "chosen_steps": chosen["steps_taken"],
                    "chosen_evidence": chosen["evidence_summary"],
                    "chosen_trajectory": chosen["trajectory"],
                    "rejected_run_id": rejected["benchmark_run_id"],
                    "rejected_outcome": rejected["actual_outcome"],
                    "rejected_failure_reason": rejected["failure_reason"],
                    "rejected_evidence": rejected["evidence_summary"],
                    "rejected_trajectory": rejected["trajectory"],
                }
            )

    (out_dir / "trajectories.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + ("\n" if records else ""),
        encoding="utf-8",
    )
    (out_dir / "preference_pairs.jsonl").write_text(
        "\n".join(json.dumps(p) for p in pairs) + ("\n" if pairs else ""),
        encoding="utf-8",
    )

    per_app = Counter(r["app"] for r in records)
    positives_count = sum(1 for r in records if r["label"] == "positive")
    negatives_count = len(records) - positives_count
    manifest = {
        "generated_at": datetime.now(UTC).isoformat(),
        "source_runs": source_runs,
        "total_trajectories": len(records),
        "positive_count": positives_count,
        "negative_count": negatives_count,
        "preference_pairs_count": len(pairs),
        "per_app": dict(sorted(per_app.items())),
        "files": {
            "trajectories": str((out_dir / "trajectories.jsonl").as_posix()),
            "preference_pairs": str((out_dir / "preference_pairs.jsonl").as_posix()),
        },
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Export live benchmark trajectories into learning_dataset.")
    parser.add_argument("--benchmarks-dir", default="", help="Override benchmarks root directory")
    args = parser.parse_args()
    base = Path(args.benchmarks_dir) if args.benchmarks_dir else None
    manifest = export_learning_dataset(base)
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
