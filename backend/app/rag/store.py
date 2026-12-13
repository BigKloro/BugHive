"""Embedded local Qdrant client and lazy-loaded ONNX FastEmbed models (zero Docker)."""

from __future__ import annotations

from functools import lru_cache

from fastembed import SparseTextEmbedding, TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from qdrant_client import QdrantClient, models

from app.core.config import Settings, get_settings


def get_local_qdrant_client(settings: Settings | None = None) -> QdrantClient:
    """Open embedded on-disk Qdrant storage."""
    cfg = settings or get_settings()
    cfg.resolved_qdrant_local_path.mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=str(cfg.resolved_qdrant_local_path))


def ensure_collection(
    client: QdrantClient,
    collection_name: str,
    dense_dim: int = 384,
    recreate: bool = False,
) -> None:
    """Create the hybrid dense + IDF sparse collection if missing."""
    exists = client.collection_exists(collection_name)
    if exists and recreate:
        client.delete_collection(collection_name)
        exists = False

    if not exists:
        client.create_collection(
            collection_name=collection_name,
            vectors_config={
                "dense": models.VectorParams(size=dense_dim, distance=models.Distance.COSINE),
            },
            sparse_vectors_config={
                "sparse": models.SparseVectorParams(modifier=models.Modifier.IDF),
            },
        )


class EmbeddingModels:
    """Lazy-initialized ONNX models (dense embedder, BM25 sparse embedder, cross-encoder)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._dense: TextEmbedding | None = None
        self._sparse: SparseTextEmbedding | None = None
        self._reranker: TextCrossEncoder | None = None

    @property
    def cache_dir(self) -> str:
        self.settings.fastembed_cache_dir.mkdir(parents=True, exist_ok=True)
        return str(self.settings.fastembed_cache_dir)

    @property
    def dense(self) -> TextEmbedding:
        if self._dense is None:
            self._dense = TextEmbedding(
                model_name=self.settings.dense_embed_model,
                cache_dir=self.cache_dir,
            )
        return self._dense

    @property
    def sparse(self) -> SparseTextEmbedding:
        if self._sparse is None:
            self._sparse = SparseTextEmbedding(
                model_name=self.settings.sparse_embed_model,
                cache_dir=self.cache_dir,
            )
        return self._sparse

    @property
    def reranker(self) -> TextCrossEncoder:
        if self._reranker is None:
            self._reranker = TextCrossEncoder(
                model_name=self.settings.reranker_model,
                cache_dir=self.cache_dir,
            )
        return self._reranker


@lru_cache(maxsize=1)
def get_embedding_models() -> EmbeddingModels:
    """Process-wide lazy-loaded ONNX embedding/reranker container."""
    return EmbeddingModels(get_settings())
