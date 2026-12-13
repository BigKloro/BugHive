"""Offline tests for pasted-spec parsing, Markdown chunking, and local Qdrant hybrid retrieval.

Retrieval tests use the real ONNX models only when they are already in .fastembed_cache
(HF_HUB_OFFLINE=1 is set in conftest), otherwise they are skipped. Nothing is downloaded.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from app.core.config import Settings
from app.rag.ingest import chunk_markdown_text, ingest_custom_spec
from app.rag.retriever import HybridRetriever
from app.rag.schemas import parse_pasted_spec
from app.rag.store import EmbeddingModels


def test_parse_pasted_spec_explicit_and_generated_ids() -> None:
    spec = """
# REQ-LOGIN-01 Login
Users log in with username and password.

## Cart badge
The cart badge shows the item count.

## REQ-LOGIN-01 duplicate id
Duplicates must still get a unique id.
"""
    reqs = parse_pasted_spec(spec)
    assert [r.req_id for r in reqs] == ["REQ-LOGIN-01", "SPEC-02", "SPEC-03"]
    assert reqs[0].title == "Login"
    assert reqs[2].title == "REQ-LOGIN-01 duplicate id"  # renumbered, so the cited id stays
    assert reqs[1].title == "Cart badge"
    assert reqs[1].excerpt == "The cart badge shows the item count."
    assert all(r.source == "pasted" for r in reqs)


def test_parse_pasted_spec_plain_text_and_empty() -> None:
    assert parse_pasted_spec("") == []
    assert parse_pasted_spec("   \n ") == []
    reqs = parse_pasted_spec("- Search returns matching products\n- Empty query shows all")
    assert len(reqs) == 1
    assert reqs[0].req_id == "SPEC-01"
    assert reqs[0].title == "Search returns matching products"
    titled = parse_pasted_spec("## req-cart-02: Cart badge\nBadge shows count.\n## FR-9\nTotals add tax.")
    assert [(r.req_id, r.title) for r in titled] == [("REQ-CART-02", "Cart badge"), ("FR-9", "Totals add tax.")]
    heading_only = parse_pasted_spec("# Only a heading")
    assert [(r.req_id, r.title) for r in heading_only] == [("SPEC-01", "Only a heading")]

    jira_heading = parse_pasted_spec(
        "# DEMO-101 Checkout summary\nTotal includes tax.\n## Overview\nSee ABC-999 and ISO-9001 in body prose."
    )
    assert [(r.req_id, r.title) for r in jira_heading] == [
        ("DEMO-101", "Checkout summary"),
        ("SPEC-02", "Overview"),
    ]


def test_chunk_markdown_text_keeps_headings_and_windows_long_text() -> None:
    body = "# Title\n## Login\nUsers sign in.\n## Checkout\nTotals include tax."
    chunks = chunk_markdown_text(doc_id="DOC-1", title="Shop", body=body)
    assert len(chunks) == 1
    assert chunks[0].chunk_id == "DOC-1#c01"
    assert chunks[0].heading == "Login | Checkout"
    assert chunks[0].text.startswith("[DOC-1 | Shop | v1.0-active | status=active | Login | Checkout]")

    long_body = "## Big\n" + " ".join(f"w{i}" for i in range(600))
    long_chunks = chunk_markdown_text(doc_id="DOC-2", title="Big", body=long_body, max_words=280)
    assert len(long_chunks) == 3
    assert len({c.point_id for c in long_chunks}) == 3
    first, second = long_chunks[0].raw_body.split(), long_chunks[1].raw_body.split()
    assert first[-45:] == second[:45]


@pytest.fixture(scope="module")
def cached_models() -> EmbeddingModels:
    models = EmbeddingModels(Settings(_env_file=None))
    try:
        _ = models.dense, models.sparse, models.reranker
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"FastEmbed models not cached locally: {exc}")
    return models


@pytest.fixture
def retriever(tmp_path: Path, cached_models: EmbeddingModels) -> Iterator[HybridRetriever]:
    settings = Settings(_env_file=None, qdrant_collection="test_specs")
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    yield HybridRetriever(client=client, models_holder=cached_models, settings=settings)
    client.close()


def test_hybrid_retrieval_over_custom_specs(retriever: HybridRetriever) -> None:
    empty = retriever.search("login", mode="hybrid_rerank")
    assert empty.chunks == [] and retriever.collection_points_count() == 0

    docs = {
        "SPEC-LOGIN": "## Login\nLocked out users see an error banner after submitting credentials.",
        "SPEC-SORT": "## Sorting\nProducts can be sorted by price from low to high.",
        "SPEC-TAX": "## Checkout\nThe order total equals item subtotal plus eight percent tax.",
    }
    for doc_id, content in docs.items():
        res = ingest_custom_spec(
            doc_id=doc_id,
            title=doc_id.title(),
            content=content,
            client=retriever.client,
            models_holder=retriever.models,
            settings=retriever.settings,
        )
        assert res["chunks_indexed"] == 1
    assert retriever.collection_points_count() == 3

    for mode in ("dense_only", "hybrid_rrf", "hybrid_rerank"):
        res = retriever.search("sort products by price", mode=mode, top_k=2)
        assert res.chunks[0].doc_id == "SPEC-SORT", mode
        assert len(res.chunks) == 2
        assert set(res.latency_ms) == {"embed", "search", "rerank", "total"}
    reranked = retriever.search("locked out error", mode="hybrid_rerank", top_k=1)
    assert reranked.chunks[0].doc_id == "SPEC-LOGIN"
    assert reranked.chunks[0].rerank_score is not None

    assert retriever.search("tax", status_filter="deprecated").chunks == []

    reqs = retriever.retrieve_requirements("order total with tax", top_k=3)
    assert reqs[0].req_id == "SPEC-TAX"
    assert all(r.source == "rag" for r in reqs)
    assert len({r.req_id for r in reqs}) == len(reqs)
