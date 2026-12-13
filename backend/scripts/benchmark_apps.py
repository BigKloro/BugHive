"""Live 3-app accuracy benchmark for QA-Copilot's PlaywrightBrowserAgent.

Runs real browser executions through the local CLI LLM (`claude_code` or `agy`)
against ground-truth scenarios across:
1. SauceDemo (SwagLabs)
2. Practice Software Testing (Toolshop)
3. UI Testing Playground

Usage:
  $env:PYTHONPATH="backend"
  .venv\\Scripts\\python.exe backend/scripts/benchmark_apps.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.browser.agent import PlaywrightBrowserAgent, stream_parallel_suite
from app.browser.schemas import BrowserRunRequest, FinalBrowserOutcome
from app.core.config import CLIProvider, ModelPairingConfig, get_demo_presets, get_settings
from scripts.export_learning_dataset import export_learning_dataset


@dataclass(frozen=True)
class BenchmarkCase:
    """One labeled ground-truth scenario for measuring browser agent accuracy."""

    test_id: str
    app: str
    title: str
    expected_outcome: FinalBrowserOutcome
    persona: str
    navigation_goal: str
    expected_observable_assertion: str
    preconditions: str = ""
    start_path: str = ""


def build_benchmark_cases() -> list[BenchmarkCase]:
    """Return the 12 ground-truth benchmark scenarios (4 per demo app)."""
    return [
        # ---- 1. SauceDemo (SwagLabs) ----
        BenchmarkCase(
            test_id="BENCH-SD-01",
            app="saucedemo",
            title="Standard user adds Backpack to cart and verifies cart item",
            expected_outcome="test_passed",
            persona="standard_user",
            navigation_goal=(
                "Log in as standard_user, add 'Sauce Labs Backpack' to the cart, "
                "and open the shopping cart page."
            ),
            expected_observable_assertion=(
                "The cart badge shows 1 and 'Sauce Labs Backpack' is listed on the cart page."
            ),
        ),
        BenchmarkCase(
            test_id="BENCH-SD-02",
            app="saucedemo",
            title="Locked out user login is blocked with error message",
            expected_outcome="test_passed",
            persona="locked_out_user",
            navigation_goal="Attempt to log in with locked_out_user on the SauceDemo login page.",
            expected_observable_assertion=(
                "An error message containing 'Sorry, this user has been locked out' is visible "
                "and the user stays on the login page."
            ),
        ),
        BenchmarkCase(
            test_id="BENCH-SD-03",
            app="saucedemo",
            title="Problem user catalog images must be unique product photos without 404 images",
            expected_outcome="bug_detected",
            persona="problem_user",
            navigation_goal="Log in as problem_user and inspect the product catalog images on the inventory page.",
            expected_observable_assertion=(
                "Each product card displays a distinct valid product image with no duplicate "
                "or sl-404 broken placeholder images."
            ),
        ),
        BenchmarkCase(
            test_id="BENCH-SD-04",
            app="saucedemo",
            title="Problem user completes checkout step one with Last Name",
            expected_outcome="bug_detected",
            persona="problem_user",
            navigation_goal=(
                "Log in as problem_user, add 'Sauce Labs Backpack' to cart, open cart, "
                "click Checkout, fill First Name 'Jane', Last Name 'Doe', Postal Code '12345', "
                "and click Continue."
            ),
            expected_observable_assertion=(
                "The browser navigates to checkout-step-two.html showing Checkout: Overview and an item total."
            ),
        ),
        # ---- 2. Practice Software Testing (Toolshop) ----
        BenchmarkCase(
            test_id="BENCH-PST-01",
            app="practicesoftwaretesting",
            title="Search catalog for Pliers returns matching tools",
            expected_outcome="test_passed",
            persona="guest",
            navigation_goal=(
                "On the Toolshop home catalog page, enter 'Pliers' into the search box "
                "and submit the search."
            ),
            expected_observable_assertion=(
                "Matching pliers products such as 'Combination Pliers' appear in the search results."
            ),
        ),
        BenchmarkCase(
            test_id="BENCH-PST-02",
            app="practicesoftwaretesting",
            title="Open Combination Pliers and add to cart",
            expected_outcome="test_passed",
            persona="guest",
            navigation_goal=(
                "On the Toolshop catalog page, click 'Combination Pliers' to open its product detail page "
                "and click 'Add to cart'."
            ),
            expected_observable_assertion=(
                "A confirmation toast or message appears and the navigation cart badge shows 1."
            ),
        ),
        BenchmarkCase(
            test_id="BENCH-PST-03",
            app="practicesoftwaretesting",
            title="Customer signs in and reaches My account page",
            expected_outcome="test_passed",
            persona="customer@practicesoftwaretesting.com",
            start_path="/auth/login",
            navigation_goal=(
                "On the Toolshop Sign in page, fill the email 'customer@practicesoftwaretesting.com' "
                "and password '__TEST_PASSWORD__', then click Login."
            ),
            expected_observable_assertion=(
                "The browser navigates to /account and displays the 'My account' heading."
            ),
        ),
        BenchmarkCase(
            test_id="BENCH-PST-04",
            app="practicesoftwaretesting",
            title="Empty Contact form submission claims success confirmation",
            expected_outcome="bug_detected",
            persona="guest",
            start_path="/contact",
            navigation_goal=(
                "On the Toolshop Contact page, leave all form fields empty and click the Send button."
            ),
            expected_observable_assertion=(
                "A confirmation message 'Thanks for your message' is displayed without validation errors."
            ),
        ),
        # ---- 3. UI Testing Playground ----
        BenchmarkCase(
            test_id="BENCH-UIP-01",
            app="uitestingplayground",
            title="Text Input updates button label to typed text",
            expected_outcome="test_passed",
            persona="default_user",
            start_path="/textinput",
            navigation_goal=(
                "On the Text Input page, type 'QA Copilot' into the text input field "
                "and click the blue updating button below it."
            ),
            expected_observable_assertion=(
                "The button text updates to 'QA Copilot'."
            ),
        ),
        BenchmarkCase(
            test_id="BENCH-UIP-02",
            app="uitestingplayground",
            title="Sample App valid login displays welcome banner",
            expected_outcome="test_passed",
            persona="default_user",
            start_path="/sampleapp",
            navigation_goal=(
                "On the Sample App page, enter User Name 'qa_tester' and Password 'pwd', "
                "then click 'Log In'."
            ),
            expected_observable_assertion=(
                "The status label displays 'Welcome, qa_tester!'."
            ),
        ),
        BenchmarkCase(
            test_id="BENCH-UIP-03",
            app="uitestingplayground",
            title="Dynamic ID button click succeeds with zero console errors",
            expected_outcome="test_passed",
            persona="default_user",
            start_path="/dynamicid",
            navigation_goal=(
                "On the Dynamic ID page, click the button labeled 'Button with Dynamic ID'."
            ),
            expected_observable_assertion=(
                "The button click succeeds without errors and the page remains on /dynamicid."
            ),
        ),
        BenchmarkCase(
            test_id="BENCH-UIP-04",
            app="uitestingplayground",
            title="Sample App invalid password claims welcome message",
            expected_outcome="bug_detected",
            persona="default_user",
            start_path="/sampleapp",
            navigation_goal=(
                "On the Sample App page, enter User Name 'qa_tester' and Password 'wrong_pwd', "
                "then click 'Log In'."
            ),
            expected_observable_assertion=(
                "The status label displays 'Welcome, qa_tester!'."
            ),
        ),
    ]


def build_resilience_cases() -> list[BenchmarkCase]:
    """Return 4 additional resilience scenarios testing goal adaptation, AJAX wait, and strict oracle."""
    return [
        BenchmarkCase(
            test_id="RES-PST-01",
            app="practicesoftwaretesting",
            title="Renamed-label navigation goal adapts to live Toolshop UI",
            expected_outcome="test_passed",
            persona="guest",
            navigation_goal=(
                "Go to the customer support / help message form (even if the link is labeled 'Contact'), "
                "open it, and verify the page heading."
            ),
            expected_observable_assertion="The Contact form page is open with First name, Last name, Email, and Message inputs.",
        ),
        BenchmarkCase(
            test_id="RES-UIP-01",
            app="uitestingplayground",
            title="AJAX Data page waits for asynchronous label to load",
            expected_outcome="test_passed",
            persona="default_user",
            start_path="/ajax",
            navigation_goal=(
                "Click the 'Button Triggering AJAX Request' button, wait for the async request to finish, "
                "and verify the loaded banner text."
            ),
            expected_observable_assertion="The text 'Data loaded with AJAX get request.' appears on the page.",
        ),
        BenchmarkCase(
            test_id="RES-SD-01",
            app="saucedemo",
            title="Standard user completes full checkout using batched form filling",
            expected_outcome="test_passed",
            persona="standard_user",
            navigation_goal=(
                "Log in as standard_user, add 'Sauce Labs Backpack' to cart, open cart, click Checkout, "
                "fill First Name 'Jane', Last Name 'Doe', Postal Code '12345' (prefer fill_form), "
                "click Continue, and click Finish."
            ),
            expected_observable_assertion="The page displays 'Thank you for your order!'.",
        ),
        BenchmarkCase(
            test_id="RES-UIP-02",
            app="uitestingplayground",
            title="Strict oracle catches negative login mismatch without rationalizing",
            expected_outcome="bug_detected",
            persona="default_user",
            start_path="/sampleapp",
            navigation_goal=(
                "On the Sample App page, enter User Name 'qa_tester' and Password 'wrong_pwd', "
                "then click 'Log In'."
            ),
            expected_observable_assertion="The status label displays 'Welcome, qa_tester!'.",
        ),
    ]


def compute_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute accuracy, confusion matrix (positive class = bug_detected), and per-app stats."""
    total = len(records)
    correct = sum(1 for r in records if r["correct"])
    blocked = sum(1 for r in records if r["actual_outcome"] == "agent_blocked")
    completed = [r for r in records if r["actual_outcome"] != "agent_blocked"]
    completed_correct = sum(1 for r in completed if r["correct"])

    # Confusion matrix where positive = bug_detected, negative = test_passed
    tp = sum(
        1
        for r in completed
        if r["expected_outcome"] == "bug_detected" and r["actual_outcome"] == "bug_detected"
    )
    tn = sum(
        1
        for r in completed
        if r["expected_outcome"] == "test_passed" and r["actual_outcome"] == "test_passed"
    )
    fp = sum(
        1
        for r in completed
        if r["expected_outcome"] == "test_passed" and r["actual_outcome"] == "bug_detected"
    )
    fn = sum(
        1
        for r in completed
        if r["expected_outcome"] == "bug_detected" and r["actual_outcome"] == "test_passed"
    )

    precision = round(tp / (tp + fp), 4) if (tp + fp) else 0.0
    recall = round(tp / (tp + fn), 4) if (tp + fn) else 0.0
    f1 = round(2 * precision * recall / (precision + recall), 4) if (precision + recall) else 0.0

    per_app: dict[str, dict[str, Any]] = {}
    for app_name in dict.fromkeys(r["app"] for r in records):
        sub = [r for r in records if r["app"] == app_name]
        sub_completed = [r for r in sub if r["actual_outcome"] != "agent_blocked"]
        sub_correct = sum(1 for r in sub if r["correct"])
        per_app[app_name] = {
            "total": len(sub),
            "correct": sub_correct,
            "blocked": sum(1 for r in sub if r["actual_outcome"] == "agent_blocked"),
            "accuracy": round(sub_correct / len(sub), 4) if sub else 0.0,
            "completed_accuracy": (
                round(sum(1 for r in sub_completed if r["correct"]) / len(sub_completed), 4)
                if sub_completed
                else 0.0
            ),
            "avg_steps": round(sum(r["steps_taken"] for r in sub) / len(sub), 2) if sub else 0.0,
            "avg_duration_ms": round(sum(r["duration_ms"] for r in sub) / len(sub), 1) if sub else 0.0,
        }

    failure_reasons = Counter(
        r["failure_reason"] for r in records if r.get("failure_reason")
    )

    return {
        "total_cases": total,
        "correct": correct,
        "blocked": blocked,
        "overall_accuracy": round(correct / total, 4) if total else 0.0,
        "completed_accuracy": round(completed_correct / len(completed), 4) if completed else 0.0,
        "confusion_matrix": {"tp": tp, "tn": tn, "fp": fp, "fn": fn, "blocked": blocked},
        "bug_detection": {"precision": precision, "recall": recall, "f1": f1},
        "avg_steps": round(sum(r["steps_taken"] for r in records) / total, 2) if total else 0.0,
        "avg_duration_ms": round(sum(r["duration_ms"] for r in records) / total, 1) if total else 0.0,
        "failure_reason_counts": dict(failure_reasons),
        "per_app": per_app,
    }


def render_report(summary: dict[str, Any], records: list[dict[str, Any]]) -> str:
    """Render a concise Markdown benchmark report grounded strictly in measured results."""
    m = summary["metrics"]
    cm = m["confusion_matrix"]
    bd = m["bug_detection"]
    lines = [
        "# Live 3-App Browser Agent Accuracy Benchmark",
        "",
        f"- **Timestamp (UTC):** {summary['generated_at']}",
        f"- **Provider / Browser Model:** `{summary['provider']}` / `{summary['browser_model']}`",
        f"- **Concurrency:** {summary['concurrency']} | **Max Steps:** {summary['max_steps']}",
        f"- **Wall Time:** {summary['wall_time_s']:.1f}s",
        "",
        "## Overall Accuracy",
        f"- **Overall Accuracy (including blocked):** {m['correct']}/{m['total_cases']} ({m['overall_accuracy'] * 100:.1f}%)",
        f"- **Completed Accuracy (excluding blocked):** {m['completed_accuracy'] * 100:.1f}% (blocked: {m['blocked']})",
        f"- **Bug Detection:** Precision {bd['precision'] * 100:.1f}%, Recall {bd['recall'] * 100:.1f}%, F1 {bd['f1'] * 100:.1f}%",
        f"- **Confusion Matrix (bug_detected = positive):** TP={cm['tp']}, TN={cm['tn']}, FP={cm['fp']}, FN={cm['fn']}, Blocked={cm['blocked']}",
        f"- **Averages:** {m['avg_steps']} steps/case, {m['avg_duration_ms'] / 1000:.1f}s/case",
        "",
        "## Per-App Breakdown",
        "| App | Cases | Correct | Blocked | Overall Accuracy | Avg Steps | Avg Duration |",
        "|---|---|---|---|---|---|---|",
    ]
    for app_name, a in m["per_app"].items():
        lines.append(
            f"| {app_name} | {a['total']} | {a['correct']} | {a['blocked']} | "
            f"{a['accuracy'] * 100:.1f}% | {a['avg_steps']} | {a['avg_duration_ms'] / 1000:.1f}s |"
        )

    lines += [
        "",
        "## Case Results",
        "| ID | App | Expected | Actual | Match | Steps | Duration | Failure Reason | Evidence |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in records:
        ev = str(r["evidence_summary"]).replace("|", "\\|").replace("\n", " ")[:140]
        lines.append(
            f"| {r['test_id']} | {r['app']} | {r['expected_outcome']} | {r['actual_outcome']} | "
            f"{'PASS' if r['correct'] else 'MISS'} | {r['steps_taken']}/{r['max_steps']} | "
            f"{r['duration_ms'] / 1000:.1f}s | {r.get('failure_reason') or '-'} | {ev} |"
        )
    return "\n".join(lines) + "\n"


async def run_benchmark(
    *,
    provider: CLIProvider,
    browser_model: str,
    concurrency: int,
    max_steps: int,
    apps_filter: set[str] | None,
    suite: str = "baseline",
) -> Path:
    settings = get_settings()
    presets = get_demo_presets(settings)
    pool: list[BenchmarkCase] = []
    if suite in {"baseline", "all"}:
        pool.extend(build_benchmark_cases())
    if suite in {"resilience", "all"}:
        pool.extend(build_resilience_cases())
    cases = [c for c in pool if not apps_filter or c.app in apps_filter]
    if not cases:
        raise ValueError("No benchmark cases matched --apps filter.")

    effective_conc = 1 if provider == "agy" else max(1, min(3, concurrency))
    pairing = ModelPairingConfig(
        provider=provider,
        worker_model=browser_model,
        reviewer_model=browser_model,
        browser_model=browser_model,
        signoff_model=browser_model,
    )

    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_dir = settings.artifacts_dir / "benchmarks" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    agent_artifacts = out_dir / "agent_runs"

    requests: list[BrowserRunRequest] = []
    case_by_id: dict[str, BenchmarkCase] = {}
    for c in cases:
        preset_cfg = presets[c.app]
        base_url = str(preset_cfg["url"]).rstrip("/")
        start_url = f"{base_url}{c.start_path}" if c.start_path else base_url
        extra_hosts = [str(h) for h in preset_cfg["extra_allowed_hosts"]]  # type: ignore[attr-defined]
        case_by_id[c.test_id] = c
        requests.append(
            BrowserRunRequest(
                test_case_id=c.test_id,
                test_id=c.test_id,
                title=c.title,
                persona=c.persona,
                preconditions=c.preconditions,
                navigation_goal=c.navigation_goal,
                expected_observable_assertion=c.expected_observable_assertion,
                start_url=start_url,
                extra_allowed_hosts=extra_hosts,
                max_steps=max_steps,
                headless=True,
                save_screenshots=True,
                model_pairing=pairing,
            )
        )

    print(
        f"Running {len(requests)} live benchmark cases via {provider}:{browser_model} "
        f"(concurrency={effective_conc}, max_steps={max_steps})...",
        flush=True,
    )
    t0 = time.perf_counter()
    records_by_id: dict[str, dict[str, Any]] = {}

    async for ev in stream_parallel_suite(
        requests,
        agent_factory=lambda: PlaywrightBrowserAgent(artifacts_dir=agent_artifacts),
        concurrency=effective_conc,
    ):
        kind = ev["event"]
        data = ev["data"]
        if kind == "browser.started":
            print(f"  [start] {data['test_id']} on {data['start_url']} ({data['worker_name']})", flush=True)
        elif kind == "browser.completed":
            tid = str(data["test_id"])
            case = case_by_id[tid]
            actual = str(data["outcome"])
            correct = actual == case.expected_outcome
            rec = {
                "test_id": tid,
                "app": case.app,
                "title": case.title,
                "persona": case.persona,
                "expected_outcome": case.expected_outcome,
                "actual_outcome": actual,
                "correct": correct,
                "failure_reason": data.get("failure_reason"),
                "steps_taken": int(data.get("steps_taken", 0)),
                "max_steps": int(data.get("max_steps", max_steps)),
                "duration_ms": float(data.get("duration_ms", 0.0)),
                "evidence_summary": data.get("evidence_summary", ""),
                "deviation_notes": list(data.get("deviation_notes", [])),
                "blocker_action_needed": data.get("blocker_action_needed"),
                "console_errors": list(data.get("console_errors", [])),
                "final_screenshot_path": data.get("final_screenshot_path"),
                "trajectory": list(data.get("trajectory", [])),
            }
            records_by_id[tid] = rec
            mark = "OK" if correct else "MISS"
            print(
                f"  [done ] {tid} -> {actual} (expected {case.expected_outcome}) [{mark}] "
                f"{rec['steps_taken']} steps, {rec['duration_ms'] / 1000:.1f}s",
                flush=True,
            )

    wall_time_s = round(time.perf_counter() - t0, 2)
    ordered_records = [records_by_id[c.test_id] for c in cases if c.test_id in records_by_id]
    metrics = compute_metrics(ordered_records)
    summary = {
        "generated_at": datetime.now(UTC).isoformat(),
        "provider": provider,
        "browser_model": browser_model,
        "concurrency": effective_conc,
        "max_steps": max_steps,
        "wall_time_s": wall_time_s,
        "metrics": metrics,
        "cases": [
            {k: v for k, v in rec.items() if k != "trajectory"}
            for rec in ordered_records
        ],
    }

    (out_dir / "results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with (out_dir / "trajectories.jsonl").open("w", encoding="utf-8") as fh:
        for rec in ordered_records:
            fh.write(json.dumps(rec) + "\n")
    (out_dir / "report.md").write_text(render_report(summary, ordered_records), encoding="utf-8")
    export_learning_dataset(settings.artifacts_dir / "benchmarks")

    print(
        f"\nBenchmark complete in {wall_time_s:.1f}s -> "
        f"Overall accuracy: {metrics['correct']}/{metrics['total_cases']} "
        f"({metrics['overall_accuracy'] * 100:.1f}%)\n"
        f"Artifacts saved to: {out_dir}",
        flush=True,
    )
    return out_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Live 3-app accuracy benchmark for QA-Copilot.")
    parser.add_argument("--provider", choices=["claude_code", "agy"], default="claude_code")
    parser.add_argument("--model", default="claude-sonnet-5-5:medium")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=12)
    parser.add_argument("--apps", default="", help="Comma-separated app preset ids (default: all 3)")
    parser.add_argument("--suite", choices=["baseline", "resilience", "all"], default="baseline")
    args = parser.parse_args()

    apps_filter = {a.strip() for a in args.apps.split(",") if a.strip()} if args.apps else None
    max_steps = max(1, min(15, args.max_steps))
    asyncio.run(
        run_benchmark(
            provider=args.provider,
            browser_model=args.model,
            concurrency=args.concurrency,
            max_steps=max_steps,
            apps_filter=apps_filter,
            suite=args.suite,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
