"""Markdown chunking and local Qdrant ingestion for demo corpus and custom uploaded specs."""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import yaml
from qdrant_client import QdrantClient, models

from app.core.config import Settings, get_settings
from app.rag.store import (
    EmbeddingModels,
    ensure_collection,
    get_embedding_models,
    get_local_qdrant_client,
)

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)


@dataclass(frozen=True)
class DocumentChunk:
    """Chunked Markdown unit ready for dense + sparse embedding."""

    chunk_id: str
    point_id: str
    doc_id: str
    doc_type: str
    feature_area: str
    version: str
    status: str
    title: str
    heading: str
    raw_body: str
    text: str


def parse_markdown_doc(path: Path) -> tuple[dict[str, str], str]:
    """Parse YAML frontmatter and Markdown body from a corpus file."""
    content = path.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(content)
    if not match:
        return {"doc_id": path.stem, "title": path.stem}, content
    meta = yaml.safe_load(match.group(1)) or {}
    body = match.group(2).strip()
    return {k: str(v) for k, v in meta.items()}, body


def _split_sections(body: str) -> list[tuple[str, str]]:
    lines = body.splitlines()
    sections: list[tuple[str, list[str]]] = []
    current_heading = "Overview"
    current_lines: list[str] = []

    for line in lines:
        if line.startswith("# ") and not sections and not current_lines:
            continue
        if line.startswith("## "):
            if current_lines:
                sections.append((current_heading, current_lines))
            current_heading = line[3:].strip()
            current_lines = []
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_heading, current_lines))

    return [(h, "\n".join(ls).strip()) for h, ls in sections if "\n".join(ls).strip()]


def _word_windows(text: str, max_words: int = 280, overlap_words: int = 45) -> list[str]:
    words = text.split()
    if len(words) <= max_words:
        return [text]
    windows: list[str] = []
    step = max(1, max_words - overlap_words)
    start = 0
    while start < len(words):
        windows.append(" ".join(words[start : start + max_words]))
        if start + max_words >= len(words):
            break
        start += step
    return windows


def chunk_markdown_text(
    *,
    doc_id: str,
    title: str,
    body: str,
    doc_type: str = "spec",
    feature_area: str = "general",
    version: str = "v1.0-active",
    status: str = "active",
    max_words: int = 280,
    overlap_words: int = 45,
) -> list[DocumentChunk]:
    """Chunk Markdown body preserving section headings and metadata prefix."""
    sections = _split_sections(body) or [("Body", body)]
    grouped_blocks: list[tuple[str, str]] = []
    acc_headings: list[str] = []
    acc_texts: list[str] = []
    acc_words = 0

    for heading, sec_text in sections:
        sec_words = len(sec_text.split())
        if acc_texts and acc_words + sec_words > max_words:
            grouped_blocks.append((" | ".join(acc_headings), "\n\n".join(acc_texts)))
            acc_headings = [heading]
            acc_texts = [f"## {heading}\n{sec_text}"]
            acc_words = sec_words
        else:
            acc_headings.append(heading)
            acc_texts.append(f"## {heading}\n{sec_text}")
            acc_words += sec_words

    if acc_texts:
        grouped_blocks.append((" | ".join(acc_headings), "\n\n".join(acc_texts)))

    chunks: list[DocumentChunk] = []
    chunk_idx = 1
    for heading, block_text in grouped_blocks:
        for window in _word_windows(block_text, max_words=max_words, overlap_words=overlap_words):
            chunk_id = f"{doc_id}#c{chunk_idx:02d}"
            point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))
            header = f"[{doc_id} | {title} | {version} | status={status} | {heading}]"
            chunks.append(
                DocumentChunk(
                    chunk_id=chunk_id,
                    point_id=point_id,
                    doc_id=doc_id,
                    doc_type=doc_type,
                    feature_area=feature_area,
                    version=version,
                    status=status,
                    title=title,
                    heading=heading,
                    raw_body=window,
                    text=f"{header}\n{window}",
                )
            )
            chunk_idx += 1
    return chunks


def chunk_document(path: Path) -> list[DocumentChunk]:
    """Read and chunk a single Markdown file."""
    meta, body = parse_markdown_doc(path)
    return chunk_markdown_text(
        doc_id=meta.get("doc_id", path.stem),
        title=meta.get("title", path.stem),
        body=body,
        doc_type=meta.get("doc_type", "spec"),
        feature_area=meta.get("feature_area", "general"),
        version=meta.get("version", "v2.1-active"),
        status=meta.get("status", "active"),
    )


def _upsert_chunks(
    chunks: list[DocumentChunk],
    *,
    client: QdrantClient,
    emb: EmbeddingModels,
    collection_name: str,
    recreate: bool = False,
    batch_size: int = 64,
) -> int:
    texts = [c.text for c in chunks]
    dense_vectors = [vec.tolist() for vec in emb.dense.passage_embed(texts)]
    sparse_vectors = list(emb.sparse.embed(texts))
    ensure_collection(client, collection_name, dense_dim=len(dense_vectors[0]), recreate=recreate)

    for start in range(0, len(chunks), batch_size):
        batch_chunks = chunks[start : start + batch_size]
        batch_dense = dense_vectors[start : start + batch_size]
        batch_sparse = sparse_vectors[start : start + batch_size]
        points = [
            models.PointStruct(
                id=chunk.point_id,
                vector={
                    "dense": d_vec,
                    "sparse": models.SparseVector(
                        indices=s_vec.indices.tolist(),
                        values=s_vec.values.tolist(),
                    ),
                },
                payload={
                    "chunk_id": chunk.chunk_id,
                    "doc_id": chunk.doc_id,
                    "doc_type": chunk.doc_type,
                    "feature_area": chunk.feature_area,
                    "version": chunk.version,
                    "status": chunk.status,
                    "title": chunk.title,
                    "heading": chunk.heading,
                    "raw_body": chunk.raw_body,
                    "text": chunk.text,
                },
            )
            for chunk, d_vec, s_vec in zip(batch_chunks, batch_dense, batch_sparse, strict=True)
        ]
        client.upsert(collection_name=collection_name, points=points)
    return len(chunks)


def ingest_corpus(
    *,
    recreate: bool = False,
    client: QdrantClient | None = None,
    models_holder: EmbeddingModels | None = None,
    settings: Settings | None = None,
) -> dict[str, int | float | str]:
    """Ingest all Markdown files under data/corpus into embedded local Qdrant."""
    t0 = time.perf_counter()
    cfg = settings or get_settings()
    emb = models_holder or get_embedding_models()
    q_client = client or get_local_qdrant_client(cfg)

    md_files = sorted(cfg.corpus_dir.glob("*.md"))
    if not md_files:
        raise FileNotFoundError(f"No Markdown corpus files found in {cfg.corpus_dir}")

    all_chunks: list[DocumentChunk] = []
    for path in md_files:
        all_chunks.extend(chunk_document(path))

    indexed = _upsert_chunks(
        all_chunks,
        client=q_client,
        emb=emb,
        collection_name=cfg.qdrant_collection,
        recreate=recreate,
    )
    return {
        "docs_indexed": len(md_files),
        "chunks_indexed": indexed,
        "collection": cfg.qdrant_collection,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }


def ingest_custom_spec(
    *,
    doc_id: str,
    title: str,
    content: str,
    feature_area: str = "custom",
    version: str = "v1.0-active",
    client: QdrantClient | None = None,
    models_holder: EmbeddingModels | None = None,
    settings: Settings | None = None,
) -> dict[str, int | float | str]:
    """Chunk and upsert a single user-supplied Markdown spec into local Qdrant."""
    t0 = time.perf_counter()
    cfg = settings or get_settings()
    emb = models_holder or get_embedding_models()
    q_client = client or get_local_qdrant_client(cfg)

    chunks = chunk_markdown_text(
        doc_id=doc_id.strip(),
        title=title.strip(),
        body=content.strip(),
        doc_type="custom_spec",
        feature_area=feature_area.strip() or "custom",
        version=version.strip() or "v1.0-active",
        status="active",
    )
    indexed = _upsert_chunks(
        chunks,
        client=q_client,
        emb=emb,
        collection_name=cfg.qdrant_collection,
        recreate=False,
    )
    return {
        "doc_id": doc_id.strip(),
        "chunks_indexed": indexed,
        "collection": cfg.qdrant_collection,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }
