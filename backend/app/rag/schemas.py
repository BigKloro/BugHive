"""Schemas for local hybrid RAG search and normalized SIT requirement specs."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

RetrievalMode = Literal["dense_only", "hybrid_rrf", "hybrid_rerank"]
DocStatusFilter = Literal["active", "deprecated"]

_EXPLICIT_REQ_ID_RE = re.compile(
    r"\b((?:REQ|PRD|US|SPEC|VAL|POL|BUG|FR|NFR)-[A-Z0-9]+(?:-[A-Z0-9]+)?)\b",
    re.IGNORECASE,
)
_HEADING_JIRA_KEY_RE = re.compile(r"^([A-Z][A-Z0-9]{1,9}-\d+)\b")


class RequirementSpec(BaseModel):
    """Normalized requirement unit coming from either pasted Markdown or local Qdrant RAG."""

    req_id: str
    title: str
    source: Literal["pasted", "rag"]
    version: str = "active"
    excerpt: str
    score: float | None = None


class RetrievedChunk(BaseModel):
    """Single document chunk retrieved from local Qdrant."""

    chunk_id: str
    doc_id: str
    title: str
    doc_type: str
    feature_area: str
    version: str
    status: str
    heading: str
    text: str
    score: float
    rrf_rank: int
    rerank_score: float | None = None


class SearchRequest(BaseModel):
    """Query parameters for searching the local knowledge base."""

    query: str = Field(..., min_length=2)
    mode: RetrievalMode = "hybrid_rerank"
    top_k: int = Field(default=6, ge=1, le=20)
    candidate_k: int = Field(default=20, ge=5, le=50)
    status_filter: DocStatusFilter | None = "active"


class SearchResponse(BaseModel):
    """Local hybrid retrieval result."""

    query: str
    mode: RetrievalMode
    chunks: list[RetrievedChunk]
    latency_ms: dict[str, float]


class CustomSpecUploadRequest(BaseModel):
    """Request to index a user-supplied Markdown spec into the local knowledge base."""

    doc_id: str = Field(..., min_length=2, max_length=64)
    title: str = Field(..., min_length=2, max_length=200)
    feature_area: str = Field(default="custom", max_length=64)
    version: str = Field(default="v1.0-active", max_length=40)
    content: str = Field(..., min_length=10)


def parse_pasted_spec(pasted_spec: str) -> list[RequirementSpec]:
    """Parse user-pasted Markdown/text requirements into traceable RequirementSpec blocks."""
    cleaned = (pasted_spec or "").strip()
    if not cleaned:
        return []

    sections: list[tuple[str, str]] = []
    cur_heading = ""
    cur_lines: list[str] = []

    for line in cleaned.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            if cur_lines:
                sections.append((cur_heading, "\n".join(cur_lines).strip()))
            cur_heading = stripped.lstrip("#").strip()
            cur_lines = []
        else:
            cur_lines.append(line)
    if cur_lines:
        sections.append((cur_heading, "\n".join(cur_lines).strip()))

    non_empty = [(h, b) for h, b in sections if b]
    if not non_empty:
        non_empty = [(cur_heading or "Pasted Requirement", cleaned)]

    specs: list[RequirementSpec] = []
    seen_ids: set[str] = set()
    seq = 1
    for heading, body in non_empty:
        match = (
            _EXPLICIT_REQ_ID_RE.search(heading)
            or _HEADING_JIRA_KEY_RE.match(heading.strip())
            or _EXPLICIT_REQ_ID_RE.search(body[:120])
        )
        candidate_id = match.group(1).upper() if match else ""
        if not candidate_id or candidate_id in seen_ids:
            while (candidate_id := f"SPEC-{seq:02d}") in seen_ids:
                seq += 1
        seen_ids.add(candidate_id)
        seq += 1

        if match and heading.strip().upper().startswith(candidate_id):
            heading = heading.strip()[len(candidate_id) :].lstrip(" :-–—\t")
        title = heading or body.splitlines()[0].lstrip("-* ").strip()[:100] or candidate_id
        specs.append(
            RequirementSpec(
                req_id=candidate_id,
                title=title,
                source="pasted",
                version="user-spec",
                excerpt=body[:900].strip(),
            )
        )
    return specs
