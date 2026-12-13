"""Slim LangGraph StateGraph orchestration and Swarm-style SSE event streaming."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from app.agents.nodes import (
    finalize_suite_node,
    qa_reviewer_node,
    spec_analyst_node,
    specialist_writer_node,
)
from app.agents.schemas import (
    ALL_DIMENSIONS,
    DIMENSION_AGENT_NAME,
    ReviewVerdict,
    SwarmState,
    WriterDim,
    WriterOutput,
    WriterTask,
)
from app.core.cli_llm import create_cli_model
from app.core.config import ModelPairingConfig
from app.rag.retriever import HybridRetriever
from app.rag.schemas import RequirementSpec


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _make_writer_task(state: SwarmState, dim: WriterDim) -> WriterTask:
    outputs = state.get("writer_outputs", {})
    verdicts = state.get("verdicts", {})
    prior = outputs.get(dim)
    verdict = verdicts.get(dim)
    return {
        "dimension": dim,
        "title": state.get("title", "SIT Run"),
        "target_url": state.get("target_url", ""),
        "preset": state.get("preset", "custom"),
        "persona": state.get("persona", "default_user"),
        "requirements": state.get("requirements", []),
        "model_pairing": state.get("model_pairing") or ModelPairingConfig(),
        "prior_attempt": prior.attempt if prior is not None else 0,
        "review_feedback": verdict.feedback if verdict is not None else "",
    }


def _fan_out_writers(state: SwarmState) -> list[Send]:
    return [Send("specialist_writer", _make_writer_task(state, dim)) for dim in ALL_DIMENSIONS]


def _route_after_review(state: SwarmState) -> str | list[Send]:
    pending = state.get("pending_revisions", [])
    if not pending:
        return "finalize_suite"
    return [Send("specialist_writer", _make_writer_task(state, dim)) for dim in pending]


def build_test_gen_graph(
    retriever: HybridRetriever | None = None,
    llm_factory: Callable[..., BaseChatModel] = create_cli_model,
):
    """Compile the slim LangGraph: spec_analyst -> Send(3 writers) -> qa_reviewer -> finalize."""
    workflow = StateGraph(SwarmState)

    async def _spec_analyst(state: SwarmState) -> dict[str, Any]:
        return await spec_analyst_node(state, retriever=retriever)

    async def _specialist_writer(task: WriterTask) -> dict[str, Any]:
        return await specialist_writer_node(task, llm_factory=llm_factory)

    async def _qa_reviewer(state: SwarmState) -> dict[str, Any]:
        return await qa_reviewer_node(state, llm_factory=llm_factory)

    workflow.add_node("spec_analyst", _spec_analyst)
    workflow.add_node("specialist_writer", _specialist_writer)
    workflow.add_node("qa_reviewer", _qa_reviewer)
    workflow.add_node("finalize_suite", finalize_suite_node)

    workflow.add_edge(START, "spec_analyst")
    workflow.add_conditional_edges("spec_analyst", _fan_out_writers, ["specialist_writer"])
    workflow.add_edge("specialist_writer", "qa_reviewer")
    workflow.add_conditional_edges(
        "qa_reviewer",
        _route_after_review,
        ["specialist_writer", "finalize_suite"],
    )
    workflow.add_edge("finalize_suite", END)
    return workflow.compile()


async def stream_test_generation(
    *,
    run_id: str,
    title: str,
    target_url: str,
    preset: str,
    persona: str,
    pasted_spec: str,
    use_rag: bool,
    feature_query: str,
    model_pairing: ModelPairingConfig,
    retriever: HybridRetriever | None = None,
    llm_factory: Callable[..., BaseChatModel] = create_cli_model,
    max_revisions: int = 1,
) -> AsyncIterator[dict[str, Any]]:
    """Run the slim LangGraph test-generation swarm and yield Swarm-style SSE events."""
    graph = build_test_gen_graph(retriever=retriever, llm_factory=llm_factory)
    initial_state: SwarmState = {
        "run_id": run_id,
        "title": title,
        "target_url": target_url,
        "preset": preset,
        "persona": persona,
        "pasted_spec": pasted_spec,
        "use_rag": use_rag,
        "feature_query": feature_query,
        "model_pairing": model_pairing,
        "max_revisions": max_revisions,
        "requirements": [],
        "writer_outputs": {},
        "verdicts": {},
        "revisions": {dim: 0 for dim in ALL_DIMENSIONS},
        "pending_revisions": [],
        "final_test_cases": [],
        "spec_notes": [],
    }

    yield {
        "event": "swarm.agent_status",
        "data": {
            "agent": "spec-analyst",
            "role": "Spec Analyst",
            "model": "local-rag",
            "status": "working",
            "detail": "Parsing pasted spec & querying local Qdrant...",
            "timestamp": _now_iso(),
        },
    }

    requirements_out: list[dict[str, Any]] = []
    verdicts_out: dict[str, Any] = {}
    emitted_verdicts: set[tuple[str, int]] = set()

    async for update in graph.astream(initial_state, stream_mode="updates"):
        for node_name, payload in update.items():
            if not isinstance(payload, dict):
                continue

            if node_name == "spec_analyst":
                raw_reqs = payload.get("requirements", [])
                reqs = [
                    r if isinstance(r, RequirementSpec) else RequirementSpec.model_validate(r)
                    for r in raw_reqs
                ]
                requirements_out = [r.model_dump(mode="json") for r in reqs]
                req_ids = [r.req_id for r in reqs]
                yield {
                    "event": "swarm.agent_status",
                    "data": {
                        "agent": "spec-analyst",
                        "role": "Spec Analyst",
                        "model": "local-rag",
                        "status": "done",
                        "detail": f"Prepared {len(reqs)} requirement(s): {', '.join(req_ids[:6])}",
                        "timestamp": _now_iso(),
                    },
                }
                yield {
                    "event": "swarm.message",
                    "data": {
                        "sender": "spec-analyst",
                        "recipient": "all-writers",
                        "kind": "handoff",
                        "text": f"Normalized {len(reqs)} requirement(s) ({', '.join(req_ids)}). Fanning out to 3 parallel test writers.",
                        "timestamp": _now_iso(),
                    },
                }
                for dim in ALL_DIMENSIONS:
                    yield {
                        "event": "swarm.agent_status",
                        "data": {
                            "agent": DIMENSION_AGENT_NAME[dim],
                            "role": "Test Writer",
                            "model": f"{model_pairing.provider}:{model_pairing.worker_model}",
                            "status": "working",
                            "detail": f"Drafting {dim.replace('_', ' ')} test cases...",
                            "timestamp": _now_iso(),
                        },
                    }

            elif node_name == "specialist_writer":
                for dim, raw_out in payload.get("writer_outputs", {}).items():
                    out = (
                        raw_out
                        if isinstance(raw_out, WriterOutput)
                        else WriterOutput.model_validate(raw_out)
                    )
                    yield {
                        "event": "swarm.agent_status",
                        "data": {
                            "agent": out.agent_name,
                            "role": "Test Writer",
                            "model": f"{model_pairing.provider}:{model_pairing.worker_model}",
                            "status": "done" if out.status == "ok" else "failed",
                            "detail": (
                                f"Drafted {len(out.test_cases)} test case(s) (attempt {out.attempt})"
                                if out.status == "ok"
                                else f"Failed: {out.error}"
                            ),
                            "latency_ms": out.latency_ms,
                            "timestamp": _now_iso(),
                        },
                    }
                    yield {
                        "event": "swarm.message",
                        "data": {
                            "sender": out.agent_name,
                            "recipient": "qa-reviewer",
                            "kind": "result" if out.status == "ok" else "warning",
                            "text": (
                                f"Submitted {len(out.test_cases)} {dim.replace('_', ' ')} case(s) in {out.latency_ms:.0f} ms."
                                if out.status == "ok"
                                else f"Writer failed on attempt {out.attempt}: {out.error}"
                            ),
                            "timestamp": _now_iso(),
                        },
                    }
                yield {
                    "event": "swarm.agent_status",
                    "data": {
                        "agent": "qa-reviewer",
                        "role": "QA Reviewer",
                        "model": f"{model_pairing.provider}:{model_pairing.reviewer_model}",
                        "status": "working",
                        "detail": "Reviewing test case grounding and assertions...",
                        "timestamp": _now_iso(),
                    },
                }

            elif node_name == "qa_reviewer":
                verdicts = payload.get("verdicts", {})
                pending = payload.get("pending_revisions", [])
                for dim, raw_v in verdicts.items():
                    v = (
                        raw_v
                        if isinstance(raw_v, ReviewVerdict)
                        else ReviewVerdict.model_validate(raw_v)
                    )
                    verdicts_out[dim] = v.model_dump(mode="json")
                    key = (dim, v.attempt_evaluated)
                    if key in emitted_verdicts:
                        continue
                    emitted_verdicts.add(key)
                    target_agent = DIMENSION_AGENT_NAME[dim]
                    yield {
                        "event": "swarm.message",
                        "data": {
                            "sender": "qa-reviewer",
                            "recipient": target_agent,
                            "kind": "review",
                            "text": (
                                f"Approved {target_agent} (attempt {v.attempt_evaluated})."
                                if v.passed
                                else f"Requested revision on {target_agent}: {v.feedback}"
                            ),
                            "timestamp": _now_iso(),
                        },
                    }
                for dim in pending:
                    target_agent = DIMENSION_AGENT_NAME[dim]
                    yield {
                        "event": "swarm.agent_status",
                        "data": {
                            "agent": target_agent,
                            "role": "Test Writer",
                            "model": f"{model_pairing.provider}:{model_pairing.worker_model}",
                            "status": "revising",
                            "detail": "Revising test cases based on reviewer feedback...",
                            "timestamp": _now_iso(),
                        },
                    }
                if not pending:
                    yield {
                        "event": "swarm.agent_status",
                        "data": {
                            "agent": "qa-reviewer",
                            "role": "QA Reviewer",
                            "model": f"{model_pairing.provider}:{model_pairing.reviewer_model}",
                            "status": "done",
                            "detail": "Review complete.",
                            "timestamp": _now_iso(),
                        },
                    }

            elif node_name == "finalize_suite":
                cases = payload.get("final_test_cases", [])
                yield {
                    "event": "swarm.completed",
                    "data": {
                        "run_id": run_id,
                        "requirements": requirements_out,
                        "test_cases": cases,
                        "verdicts": verdicts_out,
                        "spec_notes": payload.get("spec_notes", []),
                        "timestamp": _now_iso(),
                    },
                }
