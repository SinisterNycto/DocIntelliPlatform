"""Dense retrieval: Pinecone returns chunk IDs, MongoDB supplies the text (D2).

A chunk is served only if its document exists, isn't being deleted, and the chunk belongs to
the document's `active_version`. That makes re-ingestion and deletion invisible to readers.
"""

import asyncio
from dataclasses import dataclass
from typing import TypedDict

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app.container import Services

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

    async def dense_search():
        vector = await asyncio.to_thread(services.embedder.embed_query, query)
        # Over-fetch: some candidates may belong to replaced versions and get dropped below.
        candidates = min(top_k * 2, MAX_CANDIDATES)
        return await asyncio.to_thread(services.vectors.query, project_id, vector, candidates)

    matches = await asyncio.wait_for(dense_search(), timeout=SEARCH_TIMEOUT_S)
    if not matches:
        return []

    chunks = {
        c["_id"]: c
        async for c in db.chunks.find(
            {"_id": {"$in": [m.id for m in matches]}, "project_id": project_id}
        )
    }
    doc_ids = {ObjectId(c["document_id"]) for c in chunks.values()}
    docs = {str(d["_id"]): d async for d in db.documents.find({"_id": {"$in": list(doc_ids)}})}

    results: list[RetrievedChunk] = []
    for match in matches:
        chunk = chunks.get(match.id)
        doc = docs.get(chunk["document_id"]) if chunk else None
        if doc is None or doc["status"] == "deleting":
            continue
        if chunk["version"] != doc.get("active_version"):
            continue
        results.append(
            RetrievedChunk(
                chunk_id=match.id,
                document_id=chunk["document_id"],
                text=chunk["text"],
                score=match.score,
                source=source_for(doc, chunk.get("page")),
            )
        )
        if len(results) == top_k:
            break
    return results
