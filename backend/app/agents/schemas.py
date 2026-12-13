"""Pydantic v2 contracts and LangGraph state definitions for the slim QA test-gen swarm."""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field

from app.core.config import ModelPairingConfig
from app.rag.schemas import RequirementSpec

WriterDim = Literal["happy_path", "edge_boundary", "negative_auth"]
Severity = Literal["critical", "high", "medium", "low"]

ALL_DIMENSIONS: tuple[WriterDim, ...] = ("happy_path", "edge_boundary", "negative_auth")

DIMENSION_AGENT_NAME: dict[WriterDim, str] = {
    "happy_path": "happy-path-writer",
    "edge_boundary": "edge-writer",
    "negative_auth": "negative-auth-writer",
}

DIMENSION_PREFIX: dict[WriterDim, str] = {
    "happy_path": "HP",
    "edge_boundary": "EDGE",
    "negative_auth": "NEG",
}


class TestCaseDraft(BaseModel):
    """Structured goal-level test case emitted by a specialist writer agent."""

    test_id: str
    dimension: WriterDim
    title: str
    severity: Severity = "high"
    persona: str = "default_user"
    preconditions: str = ""
    navigation_goal: str
    expected_observable_assertion: str
    source_req_ids: list[str] = Field(default_factory=list)


class WriterBatch(BaseModel):
    """Structured LLM response from a specialist writer."""

    test_cases: list[TestCaseDraft] = Field(default_factory=list)


class WriterOutput(BaseModel):
    """Result envelope produced by a single specialist writer node."""

    dimension: WriterDim
    agent_name: str
    status: Literal["ok", "failed"]
    attempt: int = 1
    test_cases: list[TestCaseDraft] = Field(default_factory=list)
    error: str | None = None
    latency_ms: float = 0.0


class SpecNote(BaseModel):
    """Assumption, ambiguity, correction, or source note surfaced during spec/test review."""

    kind: Literal["assumption", "ambiguity", "correction", "source"]
    label: str
    detail: str


class ReviewLLMOutput(BaseModel):
    """Structured LLM verdict returned by the QA Reviewer agent."""

    passed: bool
    feedback: str = ""
    issues: list[str] = Field(default_factory=list)
    spec_notes: list[SpecNote] = Field(default_factory=list)


class ReviewVerdict(BaseModel):
    """Combined deterministic + LLM review verdict for one writer dimension."""

    dimension: WriterDim
    passed: bool
    feedback: str = ""
    issues: list[str] = Field(default_factory=list)
    spec_notes: list[SpecNote] = Field(default_factory=list)
    attempt_evaluated: int = 1


def merge_writer_outputs(
    existing: dict[WriterDim, WriterOutput] | None,
    updates: dict[WriterDim, WriterOutput] | None,
) -> dict[WriterDim, WriterOutput]:
    """Keyed dict reducer replacing active outputs per WriterDim (avoids list duplication on revisions)."""
    merged: dict[WriterDim, WriterOutput] = {}
    if existing:
        for dim, out in existing.items():
            merged[dim] = out if isinstance(out, WriterOutput) else WriterOutput.model_validate(out)
    if updates:
        for dim, out in updates.items():
            merged[dim] = out if isinstance(out, WriterOutput) else WriterOutput.model_validate(out)
    return merged


class SwarmState(TypedDict, total=False):
    """Shared LangGraph state for the slim Spec -> 3 Writers -> Reviewer -> Finalize swarm."""

    run_id: str
    title: str
    target_url: str
    preset: str
    persona: str
    pasted_spec: str
    use_rag: bool
    feature_query: str
    model_pairing: ModelPairingConfig
    max_revisions: int
    requirements: list[RequirementSpec]
    writer_outputs: Annotated[dict[WriterDim, WriterOutput], merge_writer_outputs]
    verdicts: dict[WriterDim, ReviewVerdict]
    revisions: dict[WriterDim, int]
    pending_revisions: list[WriterDim]
    final_test_cases: list[dict[str, Any]]
    spec_notes: list[dict[str, Any]]


class WriterTask(TypedDict, total=False):
    """Per-writer task payload dispatched via LangGraph Send API."""

    dimension: WriterDim
    title: str
    target_url: str
    preset: str
    persona: str
    requirements: list[RequirementSpec]
    model_pairing: ModelPairingConfig
    prior_attempt: int
    review_feedback: str
