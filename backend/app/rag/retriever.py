"""Local hybrid Qdrant retriever (dense + BM25 RRF + cross-encoder reranking)."""

from __future__ import annotations

import time

from qdrant_client import QdrantClient, models

from app.core.config import Settings, get_settings
from app.rag.schemas import (
    DocStatusFilter,
    RequirementSpec,
    RetrievalMode,
    RetrievedChunk,
    SearchResponse,
)
from app.rag.store import EmbeddingModels, get_embedding_models, get_local_qdrant_client


def _build_status_filter(status_filter: DocStatusFilter | None) -> models.Filter | None:
    if status_filter is None:
        return None
    return models.Filter(
        must=[
            models.FieldCondition(
                key="status",
                match=models.MatchValue(value=status_filter),
            )
        ]
    )


def _point_to_chunk(point: models.ScoredPoint, rrf_rank: int) -> RetrievedChunk:
    payload = point.payload or {}
    return RetrievedChunk(
        chunk_id=str(payload.get("chunk_id", "")),
        doc_id=str(payload.get("doc_id", "")),
        title=str(payload.get("title", "")),
        doc_type=str(payload.get("doc_type", "")),
        feature_area=str(payload.get("feature_area", "")),
        version=str(payload.get("version", "")),
        status=str(payload.get("status", "")),
        heading=str(payload.get("heading", "")),
        text=str(payload.get("text", "")),
        score=float(point.score),
        rrf_rank=rrf_rank,
        rerank_score=None,
    )


class HybridRetriever:
    """Embedded Qdrant hybrid search + MiniLM cross-encoder reranker."""

    def __init__(
        self,
        client: QdrantClient | None = None,
        models_holder: EmbeddingModels | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.models = models_holder or get_embedding_models()
        self.client = client or get_local_qdrant_client(self.settings)

    def collection_points_count(self) -> int:
        if not self.client.collection_exists(self.settings.qdrant_collection):
            return 0
        info = self.client.get_collection(self.settings.qdrant_collection)
        return int(info.points_count or 0)

    def search(
        self,
        query: str,
        mode: RetrievalMode = "hybrid_rerank",
        top_k: int = 6,
        candidate_k: int = 20,
        status_filter: DocStatusFilter | None = "active",
    ) -> SearchResponse:
        """Retrieve relevant specification chunks."""
        t_total = time.perf_counter()
        if not self.client.collection_exists(self.settings.qdrant_collection):
            return SearchResponse(
                query=query,
                mode=mode,
                chunks=[],
                latency_ms={"embed": 0.0, "search": 0.0, "rerank": 0.0, "total": 0.0},
            )

        q_filter = _build_status_filter(status_filter)

        t_embed = time.perf_counter()
        dense_vec = next(self.models.dense.query_embed(query)).tolist()
        sparse_raw = next(self.models.sparse.query_embed(query)) if mode != "dense_only" else None
        embed_ms = (time.perf_counter() - t_embed) * 1000.0

        t_search = time.perf_counter()
        if mode == "dense_only":
            result = self.client.query_points(
                collection_name=self.settings.qdrant_collection,
                query=dense_vec,
                using="dense",
                query_filter=q_filter,
                limit=top_k,
                with_payload=True,
            )
        else:
            assert sparse_raw is not None
            fetch_limit = candidate_k if mode == "hybrid_rerank" else top_k
            sparse_vec = models.SparseVector(
                indices=sparse_raw.indices.tolist(),
                values=sparse_raw.values.tolist(),
            )
            result = self.client.query_points(
                collection_name=self.settings.qdrant_collection,
                prefetch=[
                    models.Prefetch(query=dense_vec, using="dense", filter=q_filter, limit=candidate_k),
                    models.Prefetch(query=sparse_vec, using="sparse", filter=q_filter, limit=candidate_k),
                ],
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                limit=fetch_limit,
                with_payload=True,
            )
        search_ms = (time.perf_counter() - t_search) * 1000.0

        candidates = [_point_to_chunk(pt, rrf_rank=idx + 1) for idx, pt in enumerate(result.points)]
        rerank_ms = 0.0

        if mode == "hybrid_rerank" and candidates:
            t_rerank = time.perf_counter()
            scores = list(self.models.reranker.rerank(query, [c.text for c in candidates]))
            rerank_ms = (time.perf_counter() - t_rerank) * 1000.0
            scored = sorted(
                zip(candidates, scores, strict=True),
                key=lambda pair: float(pair[1]),
                reverse=True,
            )
            final_chunks = [
                chunk.model_copy(update={"rerank_score": round(float(score), 4), "score": round(float(score), 4)})
                for chunk, score in scored[:top_k]
            ]
        else:
            final_chunks = candidates[:top_k]

        total_ms = (time.perf_counter() - t_total) * 1000.0
        return SearchResponse(
            query=query,
            mode=mode,
            chunks=final_chunks,
            latency_ms={
                "embed": round(embed_ms, 2),
                "search": round(search_ms, 2),
                "rerank": round(rerank_ms, 2),
                "total": round(total_ms, 2),
            },
        )

    def retrieve_requirements(self, query: str, top_k: int = 6) -> list[RequirementSpec]:
        """Search active specs and return normalized RequirementSpec entries for SIT runs."""
        res = self.search(query=query, mode="hybrid_rerank", top_k=top_k, status_filter="active")
        specs: list[RequirementSpec] = []
        seen_ids: set[str] = set()
        for chunk in res.chunks:
            if chunk.doc_id in seen_ids:
                continue
            seen_ids.add(chunk.doc_id)
            specs.append(
                RequirementSpec(
                    req_id=chunk.doc_id,
                    title=chunk.title,
                    source="rag",
                    version=chunk.version,
                    excerpt=chunk.text[:900].strip(),
                    score=chunk.rerank_score if chunk.rerank_score is not None else chunk.score,
                )
            )
        return specs
