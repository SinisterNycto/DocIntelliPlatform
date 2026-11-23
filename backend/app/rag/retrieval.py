"""Dense retrieval: Pinecone returns chunk IDs, MongoDB supplies the text (D2).

A chunk is served only if its document exists, isn't being deleted, and the chunk belongs to
the document's `active_version`. That makes re-ingestion and deletion invisible to readers.
"""

import asyncio
import logging
from dataclasses import dataclass, replace
from typing import TypedDict

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app.container import Services
from app.core.config import settings
from app.rag.fusion import rrf_fuse

logger = logging.getLogger(__name__)

SEARCH_TIMEOUT_S = 10.0
MAX_CANDIDATES = 100


class Source(TypedDict):
    label: str
    url: str | None
    page: int | None


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    text: str
    score: float
    source: Source
    heading_path: tuple[str, ...] = ()


def rerank_text(chunk: RetrievedChunk) -> str:
    """What the cross-encoder reads: the text under its heading path."""
    if chunk.heading_path:
        return f"{' > '.join(chunk.heading_path)}\n\n{chunk.text}"
    return chunk.text


def source_for(doc: dict, page: int | None) -> Source:
    """v1's labels: the URL for web pages, `filename` or `filename (page N)` for uploads."""
    if doc.get("kind") == "url":
        return Source(label=doc["uri"], url=doc["uri"], page=None)
    name = doc.get("filename") or "Unknown"
    return Source(label=f"{name} (page {page})" if page else name, url=None, page=page)


async def retrieve(
    db: AsyncDatabase, services: Services, project_id: str, query: str, top_k: int
) -> list[RetrievedChunk]:
    """Best chunks for `query`, best first. Raises TimeoutError if the vector store is slow."""

    hybrid = settings.RETRIEVAL_MODE == "hybrid"
    # Over-fetch: some candidates may belong to replaced versions and get dropped below.
    window = max(settings.RERANK_CANDIDATES, top_k) if services.reranker else top_k
    candidates = min(window * 2, MAX_CANDIDATES)
    if hybrid:
        candidates = max(settings.RETRIEVAL_CANDIDATES, candidates)

    async def dense_search():
        vector = await asyncio.to_thread(services.embedder.embed_query, query)
        return await asyncio.to_thread(services.vectors.query, project_id, vector, candidates)

    async def lexical_search() -> list[str]:
        """Lexical hits are a bonus: if mongot fails, answer from the dense side alone."""
        try:
            hits = await asyncio.wait_for(
                services.lexical(db).search(project_id, query, candidates), timeout=SEARCH_TIMEOUT_S
            )
        except Exception as exc:
            logger.warning(
                "lexical search failed, using dense results only: %s", type(exc).__name__
            )
            return []
        return [h.chunk_id for h in hits]

    dense_task = asyncio.wait_for(dense_search(), timeout=SEARCH_TIMEOUT_S)
    if hybrid:
        dense, lexical_ids = await asyncio.gather(dense_task, lexical_search())
        ranked = rrf_fuse([[m.id for m in dense], lexical_ids])
    else:
        dense = await dense_task
        ranked = [(m.id, m.score) for m in dense]
    if not ranked:
        return []

    chunks = {
        c["_id"]: c
        async for c in db.chunks.find(
            {"_id": {"$in": [chunk_id for chunk_id, _ in ranked]}, "project_id": project_id}
        )
    }
    doc_ids = {ObjectId(c["document_id"]) for c in chunks.values()}
    docs = {str(d["_id"]): d async for d in db.documents.find({"_id": {"$in": list(doc_ids)}})}

    results: list[RetrievedChunk] = []
    for chunk_id, score in ranked:
        chunk = chunks.get(chunk_id)
        doc = docs.get(chunk["document_id"]) if chunk else None
        if doc is None or doc["status"] == "deleting":
            continue
        if chunk["version"] != doc.get("active_version"):
            continue
        results.append(
            RetrievedChunk(
                chunk_id=chunk_id,
                document_id=chunk["document_id"],
                text=chunk["text"],
                score=score,
                source=source_for(doc, chunk.get("page")),
                heading_path=tuple(chunk.get("heading_path") or ()),
            )
        )
        if len(results) == window:
            break
    if services.reranker is None:
        return results
    return await _rerank(services, query, results, top_k)


async def _rerank(
    services: Services, query: str, candidates: list[RetrievedChunk], top_k: int
) -> list[RetrievedChunk]:
    """Reorder by cross-encoder score (ties keep the retrieval order). A failing model must not
    take search down: keep the retrieval order."""
    try:
        scores = await asyncio.to_thread(
            services.reranker.rerank, query, [rerank_text(c) for c in candidates]
        )
    except Exception as exc:
        logger.warning("reranking failed, keeping retrieval order: %s", type(exc).__name__)
        return candidates[:top_k]
    order = sorted(range(len(candidates)), key=lambda i: -scores[i])  # sorted() is stable
    return [replace(candidates[i], score=scores[i]) for i in order[:top_k]]
