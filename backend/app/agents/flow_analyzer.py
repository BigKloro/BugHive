"""Opt-in AI Flow & Automability Analyzer for selective test execution.

Groups approved test cases into ordered business flows and tags each case's
execution readiness (`ui_ready`, `needs_db`, `multi_role`, `manual_review`)
using the configured `reviewer` CLI model. Never auto-runs; exposes a 0-token
preflight estimate so users see the call count and token disclaimer first.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.core.cli_llm import create_cli_model
from app.core.config import CLIProvider, ModelPairingConfig

AutomabilityTag = Literal["ui_ready", "needs_db", "multi_role", "manual_review"]

_AGY_CHUNK_CHAR_BUDGET = 12_000
_CLAUDE_CHUNK_CHAR_BUDGET = 26_000
_MAX_CASES_PER_CHUNK = 60


class CaseTriageItem(BaseModel):
    """Per-test-case execution readiness classification."""

    test_case_id: str
    test_id: str
    automability: AutomabilityTag = "ui_ready"
    reason: str = ""


class TestFlow(BaseModel):
    """One AI-identified business flow with dependency-ordered test cases."""

    id: str
    name: str
    description: str
    recommended_order: int = Field(..., ge=1)
    test_case_ids: list[str] = Field(default_factory=list)
    test_ids: list[str] = Field(default_factory=list)
    dependency_notes: str = ""
    automability_counts: dict[str, int] = Field(default_factory=dict)


class FlowAnalysisResult(BaseModel):
    """Persisted AI Flow analysis cached on a SIT run."""

    fingerprint: str
    provider: str
    model: str
    analyzed_at: str
    estimated_calls: int = Field(..., ge=1)
    chunk_count: int = Field(..., ge=1)
    summary: str = ""
    flows: list[TestFlow] = Field(default_factory=list)
    case_triage: dict[str, CaseTriageItem] = Field(default_factory=dict)


class FlowEstimate(BaseModel):
    """Deterministic 0-token preflight estimate shown before running AI Flow analysis."""

    approved_count: int
    chunk_count: int
    estimated_calls: int
    estimated_prompt_chars: int
    provider: CLIProvider
    model: str
    fingerprint: str
    has_cached: bool
    is_stale: bool
    disclaimer: str


# ---- Internal LLM structured output schemas ----


class _LLMCaseTriage(BaseModel):
    test_id: str
    automability: AutomabilityTag = "ui_ready"
    reason: str = ""


class _LLMFlowDraft(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=300)
    dependency_notes: str = Field(default="", max_length=300)
    test_ids: list[str] = Field(default_factory=list)


class _LLMChunkFlowResponse(BaseModel):
    summary: str = Field(default="", max_length=400)
    flows: list[_LLMFlowDraft] = Field(default_factory=list)
    triage: list[_LLMCaseTriage] = Field(default_factory=list)


class _LLMMergeFlowDraft(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=300)
    dependency_notes: str = Field(default="", max_length=300)
    source_flow_keys: list[str] = Field(default_factory=list)


class _LLMMergeResponse(BaseModel):
    summary: str = Field(default="", max_length=400)
    flows: list[_LLMMergeFlowDraft] = Field(default_factory=list)


_CHUNK_SYSTEM_PROMPT = """You are a senior QA Architect analyzing a test suite to organize test cases into logical business flows and assess execution readiness.

Rules:
1. Group the provided test cases into coherent end-to-end business flows (e.g., Authentication, Master Data Setup, Submission & Approval Workflow, Reporting, Negative/Security Checks).
2. Within each flow, order `test_ids` in the best execution dependency order (e.g., setup/create before edit/review/approve/report; happy paths before destructive/cleanup cases).
3. Order the `flows` list itself from foundational flows to downstream flows.
4. Assign EVERY provided `test_id` to exactly one flow. Only use `test_id` values present in the input.
5. Classify every `test_id` in `triage` with one `automability` tag and a concise reason (max 15 words):
   - `ui_ready`: Can be executed directly in a single-role browser UI session.
   - `needs_db`: Explicitly requires SQL/database verification or has `execution_mode` = `ui_db` / `db_only`.
   - `multi_role`: Steps require logging in as 2+ distinct user roles/personas (e.g., maker then checker/approver) in the same test.
   - `manual_review`: Requires external API/Postman calls, server log inspection, simulated backend outage/timeout, file/environment setup outside UI, or unautomatable checks.
6. Be concise and factual. Never invent test IDs."""

_MERGE_SYSTEM_PROMPT = """You are a senior QA Architect merging partial test-flow plans from chunks of a large test suite into one clean, ordered list of business flows.

Rules:
1. Merge flows that represent the same business journey across chunks by listing all matching `source_flow_keys` in dependency order.
2. Order the merged `flows` list from foundational flows to downstream flows.
3. Include EVERY provided `source_flow_key` exactly once across the output flows. Do not invent keys."""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _compact(text: str, limit: int) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(0, limit - 1)].rstrip() + "…"


def compute_suite_fingerprint(approved_cases: Sequence[dict[str, Any]]) -> str:
    """Stable SHA-256 fingerprint of approved test cases for cache staleness checks."""
    canonical = [
        {
            "id": str(tc.get("id", "")),
            "test_id": str(tc.get("test_id", "")),
            "title": str(tc.get("title", "")),
            "dimension": str(tc.get("dimension", "")),
            "category": str(tc.get("category", "")),
            "persona": str(tc.get("persona", "")),
            "preconditions": str(tc.get("preconditions", "")),
            "navigation_goal": str(tc.get("navigation_goal", "")),
            "source_req_ids": list(tc.get("source_req_ids") or []),
            "execution_mode": str(tc.get("execution_mode") or "ui"),
        }
        for tc in approved_cases
    ]
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _format_case_line(tc: dict[str, Any]) -> str:
    reqs = ",".join(tc.get("source_req_ids") or []) or "-"
    cat = (tc.get("category") or tc.get("dimension") or "general").strip()
    mode = (tc.get("execution_mode") or "ui").strip()
    persona = (tc.get("persona") or "default_user").strip()
    pre = _compact(str(tc.get("preconditions") or ""), 85)
    goal = _compact(str(tc.get("navigation_goal") or ""), 130)
    exp = _compact(str(tc.get("expected_observable_assertion") or ""), 90)
    title = _compact(str(tc.get("title") or ""), 110)
    return (
        f"- {tc['test_id']} | title: {title} | req: {reqs} | cat: {cat} | "
        f"persona: {persona} | mode: {mode} | pre: {pre or '-'} | "
        f"steps: {goal or '-'} | exp: {exp or '-'}"
    )


def _chunk_cases(
    approved_cases: Sequence[dict[str, Any]],
    provider: CLIProvider,
) -> tuple[list[list[tuple[dict[str, Any], str]]], int]:
    """Split approved cases into prompt-safe chunks respecting provider CLI limits."""
    budget = _AGY_CHUNK_CHAR_BUDGET if provider == "agy" else _CLAUDE_CHUNK_CHAR_BUDGET
    chunks: list[list[tuple[dict[str, Any], str]]] = []
    cur: list[tuple[dict[str, Any], str]] = []
    cur_chars = 0
    total_chars = 0

    for tc in approved_cases:
        line = _format_case_line(tc)
        line_len = len(line) + 1
        total_chars += line_len
        if cur and (cur_chars + line_len > budget or len(cur) >= _MAX_CASES_PER_CHUNK):
            chunks.append(cur)
            cur = []
            cur_chars = 0
        cur.append((tc, line))
        cur_chars += line_len

    if cur:
        chunks.append(cur)
    return chunks, total_chars


def estimate_flow_analysis(
    run: dict[str, Any],
) -> FlowEstimate:
    """Compute a 0-token preflight estimate and cache status for AI Flow analysis."""
    approved = [tc for tc in run.get("test_cases", []) if tc.get("approved", True)]
    pairing = ModelPairingConfig.model_validate(run["model_pairing"])
    chunks, prompt_chars = _chunk_cases(approved, pairing.provider)
    chunk_count = len(chunks)
    estimated_calls = 0 if chunk_count == 0 else (1 if chunk_count == 1 else chunk_count + 1)
    fingerprint = compute_suite_fingerprint(approved)

    cached = run.get("flow_analysis")
    has_cached = isinstance(cached, dict) and bool(cached.get("flows"))
    is_stale = has_cached and cached.get("fingerprint") != fingerprint

    if not approved:
        disclaimer = "Approve at least one test case before running AI Flow analysis."
    elif estimated_calls == 1:
        disclaimer = (
            f"This will run 1 AI call via {pairing.provider} ({pairing.reviewer_model}) "
            f"over {len(approved)} approved test case(s) and will consume CLI tokens/quota. "
            "Results are cached for this run until you re-analyze."
        )
    else:
        disclaimer = (
            f"Large suite ({len(approved)} approved test cases): this will run "
            f"{estimated_calls} AI calls ({chunk_count} chunk passes + 1 merge pass) via "
            f"{pairing.provider} ({pairing.reviewer_model}) and will consume CLI tokens/quota. "
            "Results are cached for this run until you re-analyze."
        )

    return FlowEstimate(
        approved_count=len(approved),
        chunk_count=chunk_count,
        estimated_calls=estimated_calls,
        estimated_prompt_chars=prompt_chars,
        provider=pairing.provider,
        model=pairing.reviewer_model,
        fingerprint=fingerprint,
        has_cached=has_cached,
        is_stale=is_stale,
        disclaimer=disclaimer,
    )


async def _invoke_structured(
    llm: BaseChatModel,
    schema: type[BaseModel],
    messages: list[Any],
) -> Any:
    structured = llm.with_structured_output(schema)
    if hasattr(structured, "ainvoke"):
        raw = await structured.ainvoke(messages)
    else:
        raw = await asyncio.to_thread(structured.invoke, messages)
        if inspect.isawaitable(raw):
            raw = await raw
    return raw if isinstance(raw, schema) else schema.model_validate(raw)


def _default_triage(tc: dict[str, Any]) -> CaseTriageItem:
    mode = str(tc.get("execution_mode") or "ui")
    if mode in {"ui_db", "db_only"} or bool(tc.get("db_checks")):
        return CaseTriageItem(
            test_case_id=str(tc["id"]),
            test_id=str(tc["test_id"]),
            automability="needs_db",
            reason="Requires database verification checks.",
        )
    return CaseTriageItem(
        test_case_id=str(tc["id"]),
        test_id=str(tc["test_id"]),
        automability="ui_ready",
        reason="Single-session browser UI scenario.",
    )


def _count_automability(
    case_ids: Sequence[str],
    triage_by_id: dict[str, CaseTriageItem],
) -> dict[str, int]:
    counts: dict[str, int] = {
        "ui_ready": 0,
        "needs_db": 0,
        "multi_role": 0,
        "manual_review": 0,
    }
    for cid in case_ids:
        item = triage_by_id.get(cid)
        tag = item.automability if item else "ui_ready"
        counts[tag] = counts.get(tag, 0) + 1
    return counts


async def analyze_test_flows(
    run: dict[str, Any],
    *,
    llm_factory: Callable[..., BaseChatModel] = create_cli_model,
) -> FlowAnalysisResult:
    """Run opt-in AI Flow & automability analysis over a run's approved test cases."""
    approved = [tc for tc in run.get("test_cases", []) if tc.get("approved", True)]
    if not approved:
        raise ValueError("No approved test cases available to analyze.")

    pairing = ModelPairingConfig.model_validate(run["model_pairing"])
    chunks, _ = _chunk_cases(approved, pairing.provider)
    chunk_count = len(chunks)
    estimated_calls = 1 if chunk_count == 1 else chunk_count + 1
    fingerprint = compute_suite_fingerprint(approved)

    tc_by_test_id: dict[str, dict[str, Any]] = {}
    tc_by_test_id_lower: dict[str, dict[str, Any]] = {}
    for tc in approved:
        tid = str(tc["test_id"])
        tc_by_test_id[tid] = tc
        tc_by_test_id_lower[tid.lower()] = tc

    def _resolve_tc(raw_tid: str) -> dict[str, Any] | None:
        cleaned = (raw_tid or "").strip()
        if not cleaned:
            return None
        return tc_by_test_id.get(cleaned) or tc_by_test_id_lower.get(cleaned.lower())

    llm = llm_factory(role="reviewer", pairing=pairing)
    req_lines = [
        f"- {r.get('req_id')}: {_compact(str(r.get('title') or ''), 90)}"
        for r in (run.get("requirements") or [])[:40]
        if r.get("req_id")
    ]
    req_block = "\n".join(req_lines) if req_lines else "(none listed)"

    chunk_flows: list[tuple[str, _LLMFlowDraft]] = []
    triage_by_id: dict[str, CaseTriageItem] = {}
    chunk_summaries: list[str] = []

    for c_idx, chunk in enumerate(chunks, start=1):
        lines = "\n".join(line for _, line in chunk)
        user_prompt = (
            f"Run Title: {run.get('title') or 'SIT Run'}\n"
            f"Target URL: {run.get('target_url') or ''}\n"
            f"Chunk: {c_idx} of {chunk_count}\n"
            f"Requirements / Stories:\n{req_block}\n\n"
            f"Test Cases ({len(chunk)}):\n{lines}"
        )
        resp: _LLMChunkFlowResponse = await _invoke_structured(
            llm,
            _LLMChunkFlowResponse,
            [
                SystemMessage(content=_CHUNK_SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ],
        )
        if resp.summary.strip():
            chunk_summaries.append(resp.summary.strip())
        for t in resp.triage:
            tc = _resolve_tc(t.test_id)
            if tc is None:
                continue
            cid = str(tc["id"])
            triage_by_id[cid] = CaseTriageItem(
                test_case_id=cid,
                test_id=str(tc["test_id"]),
                automability=t.automability,
                reason=_compact(t.reason, 140),
            )
        for f_idx, fl in enumerate(resp.flows, start=1):
            key = f"c{c_idx}_f{f_idx}"
            chunk_flows.append((key, fl))

    # Ensure every approved case has a triage entry (honoring deterministic DB check metadata).
    for tc in approved:
        cid = str(tc["id"])
        if cid not in triage_by_id:
            triage_by_id[cid] = _default_triage(tc)
        elif (
            triage_by_id[cid].automability == "ui_ready"
            and ((tc.get("execution_mode") or "ui") != "ui" or bool(tc.get("db_checks")))
        ):
            triage_by_id[cid] = CaseTriageItem(
                test_case_id=cid,
                test_id=str(tc["test_id"]),
                automability="needs_db",
                reason=triage_by_id[cid].reason or "Includes database verification checks.",
            )

    # Merge across chunks if multiple chunks were processed.
    raw_final_flows: list[tuple[str, str, str, list[str]]] = []
    final_summary = " ".join(chunk_summaries[:2]).strip()

    if chunk_count > 1 and chunk_flows:
        flow_lookup = {key: fl for key, fl in chunk_flows}
        merge_lines = [
            f"- {key} | name: {fl.name} | desc: {_compact(fl.description, 110)} | "
            f"cases ({len(fl.test_ids)}): {', '.join(fl.test_ids[:12])}"
            + ("..." if len(fl.test_ids) > 12 else "")
            for key, fl in chunk_flows
        ]
        merge_prompt = (
            f"Run Title: {run.get('title') or 'SIT Run'}\n"
            f"Partial flows from {chunk_count} chunks:\n" + "\n".join(merge_lines)
        )
        merge_resp: _LLMMergeResponse = await _invoke_structured(
            llm,
            _LLMMergeResponse,
            [
                SystemMessage(content=_MERGE_SYSTEM_PROMPT),
                HumanMessage(content=merge_prompt),
            ],
        )
        if merge_resp.summary.strip():
            final_summary = merge_resp.summary.strip()
        used_keys: set[str] = set()
        for mfl in merge_resp.flows:
            combined_tids: list[str] = []
            for k in mfl.source_flow_keys:
                src = flow_lookup.get(k.strip())
                if src is not None and k.strip() not in used_keys:
                    used_keys.add(k.strip())
                    combined_tids.extend(src.test_ids)
            if combined_tids:
                raw_final_flows.append(
                    (mfl.name, mfl.description, mfl.dependency_notes, combined_tids)
                )
        for key, fl in chunk_flows:
            if key not in used_keys:
                raw_final_flows.append((fl.name, fl.description, fl.dependency_notes, list(fl.test_ids)))
    else:
        for _, fl in chunk_flows:
            raw_final_flows.append((fl.name, fl.description, fl.dependency_notes, list(fl.test_ids)))

    # Deterministically reconcile case IDs so every approved case appears once and only once.
    assigned_case_ids: set[str] = set()
    final_flows: list[TestFlow] = []
    for name, desc, dep_notes, raw_tids in raw_final_flows:
        case_ids: list[str] = []
        test_ids: list[str] = []
        for raw_tid in raw_tids:
            tc = _resolve_tc(raw_tid)
            if tc is None:
                continue
            cid = str(tc["id"])
            if cid in assigned_case_ids:
                continue
            assigned_case_ids.add(cid)
            case_ids.append(cid)
            test_ids.append(str(tc["test_id"]))
        if not case_ids:
            continue
        order = len(final_flows) + 1
        final_flows.append(
            TestFlow(
                id=f"flow_{order:02d}",
                name=name.strip() or f"Flow {order}",
                description=desc.strip(),
                recommended_order=order,
                test_case_ids=case_ids,
                test_ids=test_ids,
                dependency_notes=dep_notes.strip(),
                automability_counts=_count_automability(case_ids, triage_by_id),
            )
        )

    leftover = [tc for tc in approved if str(tc["id"]) not in assigned_case_ids]
    if leftover:
        l_cids = [str(tc["id"]) for tc in leftover]
        l_tids = [str(tc["test_id"]) for tc in leftover]
        order = len(final_flows) + 1
        final_flows.append(
            TestFlow(
                id=f"flow_{order:02d}",
                name="Additional & Standalone Checks",
                description="Approved test cases not assigned to a specific upstream flow.",
                recommended_order=order,
                test_case_ids=l_cids,
                test_ids=l_tids,
                dependency_notes="Can be executed independently.",
                automability_counts=_count_automability(l_cids, triage_by_id),
            )
        )

    return FlowAnalysisResult(
        fingerprint=fingerprint,
        provider=pairing.provider,
        model=pairing.reviewer_model,
        analyzed_at=_now_iso(),
        estimated_calls=estimated_calls,
        chunk_count=chunk_count,
        summary=final_summary or f"Organized {len(approved)} approved test case(s) into {len(final_flows)} flow(s).",
        flows=final_flows,
        case_triage=triage_by_id,
    )
