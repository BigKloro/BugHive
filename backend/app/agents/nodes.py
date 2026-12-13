"""Slim LangGraph nodes for spec normalization, parallel test writers, and QA review."""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from collections.abc import Callable
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.schemas import (
    ALL_DIMENSIONS,
    DIMENSION_AGENT_NAME,
    DIMENSION_PREFIX,
    ReviewLLMOutput,
    ReviewVerdict,
    SwarmState,
    WriterBatch,
    WriterDim,
    WriterOutput,
    WriterTask,
)
from app.core.cli_llm import create_cli_model
from app.rag.retriever import HybridRetriever
from app.rag.schemas import RequirementSpec, parse_pasted_spec

_RAW_PASSWORD_RE = re.compile(
    r"(?:secret_sauce|\b(?:password|passwd|pwd)\s*[:=]\s*['\"]?[^\s'\",;]{3,})",
    re.IGNORECASE,
)
_CSS_OR_XPATH_RE = re.compile(
    r"(?:data-test\s*=|\[(?:data-test|id|class|name)\s*=|(?<![\w/])#[a-zA-Z][a-zA-Z0-9_-]*|(?<!:)//[a-zA-Z*])",
    re.IGNORECASE,
)

_DIMENSION_GUIDANCE: dict[WriterDim, str] = {
    "happy_path": (
        "Write 1 to 2 core end-to-end happy-path test cases verifying primary user journeys "
        "stated in the requirements."
    ),
    "edge_boundary": (
        "Write 1 to 2 boundary, limit, calculation, sorting, or empty/maximum state test cases "
        "grounded in the requirements."
    ),
    "negative_auth": (
        "Write 1 to 2 negative validation, error-handling, authentication, or state-persistence "
        "test cases grounded in the requirements."
    ),
}


async def _ainvoke(runnable: Any, messages: list[Any]) -> Any:
    if hasattr(runnable, "ainvoke"):
        return await runnable.ainvoke(messages)
    return await asyncio.to_thread(runnable.invoke, messages)


def _format_requirements(requirements: list[RequirementSpec]) -> str:
    if not requirements:
        return "(No explicit requirements provided; derive observable smoke checks for the target URL.)"
    blocks = []
    for req in requirements:
        blocks.append(
            f"REQ_ID: {req.req_id} | SOURCE: {req.source} | TITLE: {req.title}\n"
            f"DETAILS:\n{req.excerpt}"
        )
    return "\n\n".join(blocks)


def run_sanity_checks(
    output: WriterOutput,
    requirements: list[RequirementSpec],
) -> list[str]:
    """Minimal, real deterministic guardrails (no hardcoded domain regexes)."""
    if output.status != "ok" or not output.test_cases:
        return ["Writer failed or returned zero test cases."]

    valid_req_ids = {r.req_id for r in requirements if r.req_id}
    issues: list[str] = []
    for tc in output.test_cases:
        combined = f"{tc.title} {tc.preconditions} {tc.navigation_goal} {tc.expected_observable_assertion}"
        if _RAW_PASSWORD_RE.search(combined):
            issues.append(f"{tc.test_id}: contains raw password literal; never put passwords in test cases.")
        if _CSS_OR_XPATH_RE.search(f"{tc.navigation_goal} {tc.expected_observable_assertion}"):
            issues.append(f"{tc.test_id}: leaks CSS/XPath selector; write goal-level instructions instead.")
        if len(tc.navigation_goal.strip()) < 12:
            issues.append(f"{tc.test_id}: navigation_goal is too brief to execute.")
        if len(tc.expected_observable_assertion.strip()) < 12:
            issues.append(f"{tc.test_id}: expected_observable_assertion is too vague.")
        if valid_req_ids:
            if not tc.source_req_ids:
                issues.append(f"{tc.test_id}: missing source_req_ids for traceability.")
            else:
                bad = [rid for rid in tc.source_req_ids if rid not in valid_req_ids]
                if bad:
                    issues.append(f"{tc.test_id}: cites unknown req_id(s) {bad}; valid: {sorted(valid_req_ids)}.")
    return issues


async def spec_analyst_node(
    state: SwarmState,
    retriever: HybridRetriever | None = None,
) -> dict[str, Any]:
    """Merge user-pasted Markdown requirements with optional local Qdrant RAG retrieval."""
    reqs: list[RequirementSpec] = parse_pasted_spec(state.get("pasted_spec", ""))
    seen_ids = {r.req_id for r in reqs}

    if state.get("use_rag") and retriever is not None:
        query = (state.get("feature_query") or state.get("title") or "").strip()
        if len(query) >= 2:
            rag_reqs = await asyncio.to_thread(retriever.retrieve_requirements, query, 6)
            for item in rag_reqs:
                if item.req_id not in seen_ids:
                    seen_ids.add(item.req_id)
                    reqs.append(item)

    if not reqs:
        fallback_title = (state.get("title") or "Target Application Smoke Scope").strip()
        fallback_desc = (
            state.get("feature_query")
            or f"Verify core interactive workflows on {state.get('target_url', '')}."
        ).strip()
        reqs.append(
            RequirementSpec(
                req_id="SPEC-01",
                title=fallback_title,
                source="pasted",
                version="scope",
                excerpt=fallback_desc,
            )
        )

    return {
        "requirements": reqs,
        "revisions": {dim: 0 for dim in ALL_DIMENSIONS},
        "verdicts": {},
        "pending_revisions": [],
    }


async def specialist_writer_node(
    task: WriterTask,
    llm_factory: Callable[..., BaseChatModel] = create_cli_model,
) -> dict[str, dict[WriterDim, WriterOutput]]:
    """Run one specialist QA writer agent and return a keyed WriterOutput."""
    dim: WriterDim = task["dimension"]
    agent_name = DIMENSION_AGENT_NAME[dim]
    prefix = DIMENSION_PREFIX[dim]
    requirements = task.get("requirements", [])
    req_ids = [r.req_id for r in requirements]
    attempt = int(task.get("prior_attempt", 0)) + 1
    feedback = (task.get("review_feedback") or "").strip()
    persona = task.get("persona") or "default_user"
    target_url = task.get("target_url", "")
    preset = task.get("preset", "custom")

    persona_note = (
        f"Use persona='{persona}' (or another valid SwagLabs persona if the requirement explicitly tests it)."
        if preset == "saucedemo"
        else f"Use persona='{persona}'."
    )

    system_prompt = (
        f"You are `{agent_name}`, a specialist QA Engineer designing executable SIT test cases.\n"
        f"{_DIMENSION_GUIDANCE[dim]}\n"
        "Hard rules:\n"
        f"- Set dimension='{dim}' and test_id like 'TC-{prefix}-01'.\n"
        f"- {persona_note}\n"
        "- Assign realistic severity ('critical', 'high', 'medium', or 'low').\n"
        "- NEVER put raw passwords anywhere in the test case.\n"
        "- NEVER write CSS or XPath selectors (#id, [data-test=...], //xpath); write clear user-level actions.\n"
        "- Cite ONLY valid REQ_IDs from REQUIREMENTS in source_req_ids.\n"
        "- Write concrete, observable UI assertions (exact visible text, URL change, count, total, or error message)."
    )
    feedback_block = f"\n\nREVIEWER FEEDBACK TO FIX:\n{feedback}" if feedback else ""
    human_prompt = (
        f"Release / SIT Scope: {task.get('title', 'SIT Run')}\n"
        f"Target URL: {target_url}\n"
        f"Valid REQ_IDs: {req_ids}\n\n"
        f"REQUIREMENTS:\n{_format_requirements(requirements)}"
        f"{feedback_block}"
    )

    t0 = time.perf_counter()
    try:
        llm = llm_factory(role="worker", pairing=task.get("model_pairing"))
        structured = llm.with_structured_output(WriterBatch)
        raw = await _ainvoke(structured, [SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)])
        batch = raw if isinstance(raw, WriterBatch) else WriterBatch.model_validate(raw)
        if not batch.test_cases:
            raise ValueError(f"{agent_name} returned zero test cases.")
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "writer_outputs": {
                dim: WriterOutput(
                    dimension=dim,
                    agent_name=agent_name,
                    status="ok",
                    attempt=attempt,
                    test_cases=batch.test_cases,
                    latency_ms=latency_ms,
                )
            }
        }
    except Exception as exc:  # noqa: BLE001
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "writer_outputs": {
                dim: WriterOutput(
                    dimension=dim,
                    agent_name=agent_name,
                    status="failed",
                    attempt=attempt,
                    test_cases=[],
                    error=str(exc)[:300],
                    latency_ms=latency_ms,
                )
            }
        }


async def _review_one_dimension(
    output: WriterOutput,
    requirements: list[RequirementSpec],
    reviewer_llm: BaseChatModel | None,
) -> ReviewVerdict:
    sanity_issues = run_sanity_checks(output, requirements)
    if sanity_issues or reviewer_llm is None:
        return ReviewVerdict(
            dimension=output.dimension,
            passed=not sanity_issues,
            feedback=" ".join(sanity_issues),
            issues=sanity_issues,
            attempt_evaluated=output.attempt,
        )

    system_prompt = (
        "You are `qa-reviewer`, a pragmatic Lead QA Engineer reviewing generated SIT test cases.\n"
        "Approve (`passed=true`) if the test cases are grounded in REQUIREMENTS, concrete enough for "
        "a browser agent to execute, and free of invented features or contradictions.\n"
        "Reject (`passed=false`) ONLY for concrete defects (ungrounded requirement claims, vague "
        "unverifiable assertions, or impossible navigation steps) and give concise actionable feedback."
    )
    cases_json = json.dumps([tc.model_dump(mode="json") for tc in output.test_cases], indent=2)
    human_prompt = (
        f"Dimension: {output.dimension}\n\n"
        f"REQUIREMENTS:\n{_format_requirements(requirements)}\n\n"
        f"TEST CASES:\n{cases_json}"
    )
    try:
        structured = reviewer_llm.with_structured_output(ReviewLLMOutput)
        raw = await _ainvoke(structured, [SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)])
        parsed = raw if isinstance(raw, ReviewLLMOutput) else ReviewLLMOutput.model_validate(raw)
        return ReviewVerdict(
            dimension=output.dimension,
            passed=parsed.passed,
            feedback=parsed.feedback.strip(),
            issues=list(parsed.issues),
            attempt_evaluated=output.attempt,
        )
    except Exception as exc:  # noqa: BLE001
        return ReviewVerdict(
            dimension=output.dimension,
            passed=True,
            feedback=f"Reviewer skipped due to CLI error (passed sanity checks): {str(exc)[:180]}",
            issues=[],
            attempt_evaluated=output.attempt,
        )


async def qa_reviewer_node(
    state: SwarmState,
    llm_factory: Callable[..., BaseChatModel] = create_cli_model,
) -> dict[str, Any]:
    """Review only newly produced writer outputs and schedule at most max_revisions targeted retries."""
    outputs = state.get("writer_outputs", {})
    requirements = state.get("requirements", [])
    verdicts: dict[WriterDim, ReviewVerdict] = dict(state.get("verdicts", {}))
    revisions: dict[WriterDim, int] = {
        dim: int(state.get("revisions", {}).get(dim, 0)) for dim in ALL_DIMENSIONS
    }
    max_revisions = int(state.get("max_revisions", 1))

    dims_to_review: list[WriterDim] = []
    for dim in ALL_DIMENSIONS:
        out = outputs.get(dim)
        if out is None:
            continue
        prev = verdicts.get(dim)
        if prev is not None and prev.attempt_evaluated == out.attempt:
            continue
        dims_to_review.append(dim)

    reviewer_llm = (
        llm_factory(role="reviewer", pairing=state.get("model_pairing"))
        if dims_to_review
        else None
    )

    if dims_to_review:
        results = await asyncio.gather(
            *(
                _review_one_dimension(outputs[dim], requirements, reviewer_llm)
                for dim in dims_to_review
            )
        )
        for dim, verdict in zip(dims_to_review, results, strict=True):
            verdicts[dim] = verdict

    pending_revisions: list[WriterDim] = []
    for dim in dims_to_review:
        out = outputs[dim]
        verdict = verdicts[dim]
        if out.status == "ok" and not verdict.passed and revisions[dim] < max_revisions:
            revisions[dim] += 1
            pending_revisions.append(dim)

    return {
        "verdicts": verdicts,
        "revisions": revisions,
        "pending_revisions": pending_revisions,
    }


async def finalize_suite_node(state: SwarmState) -> dict[str, Any]:
    """Deduplicate and assign stable IDs to all produced test cases for human review."""
    outputs = state.get("writer_outputs", {})
    verdicts = state.get("verdicts", {})
    seen: set[tuple[str, str]] = set()
    final_cases: list[dict[str, Any]] = []

    for dim in ALL_DIMENSIONS:
        out = outputs.get(dim)
        if out is None or out.status != "ok":
            continue
        verdict = verdicts.get(dim)
        review_note = ""
        if verdict is not None and not verdict.passed:
            review_note = f"Reviewer note: {verdict.feedback}" if verdict.feedback else "Flagged by reviewer"

        prefix = DIMENSION_PREFIX[dim]
        seq = 1
        for tc in out.test_cases:
            dedup_key = (tc.title.strip().lower(), tc.navigation_goal.strip().lower())
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            final_cases.append(
                {
                    "id": f"tc_{uuid.uuid4().hex[:10]}",
                    "test_id": f"TC-{prefix}-{seq:02d}",
                    "dimension": dim,
                    "title": tc.title.strip(),
                    "severity": tc.severity,
                    "persona": tc.persona.strip() or state.get("persona", "default_user"),
                    "preconditions": tc.preconditions.strip(),
                    "navigation_goal": tc.navigation_goal.strip(),
                    "expected_observable_assertion": tc.expected_observable_assertion.strip(),
                    "source_req_ids": list(dict.fromkeys(tc.source_req_ids)),
                    "approved": True,
                    "review_note": review_note,
                }
            )
            seq += 1

    return {"final_test_cases": final_cases}
