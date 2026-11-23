"""LabIndex: chunk → embed → search, per corpus, in memory; run_config scores a configuration."""

import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from app.ingest.chunking import make_chunks
from app.ports import Embedder

from harness.dataset import Corpus, Item
from harness.report import summarize
from lab import legacy_chunking
from lab.config import LabConfig
from lab.corpus import LabDoc
from lab.embeddings import EmbeddingCache

TOP_K = 10


@dataclass(frozen=True)
class LabHit:
    chunk_id: str
    document: str
    text: str
    score: float


@dataclass(frozen=True)
class LabChunk:
    chunk_id: str
    document: str
    ordinal: int
    text: str
    embed_text: str


class LabIndex:
    def __init__(self, chunks: list[LabChunk], vectors: np.ndarray, embedder: Embedder):
        self.chunks = chunks
        self.vectors = vectors
        self.embedder = embedder

    @classmethod
    def build(
        cls, config: LabConfig, docs: list[LabDoc], embedder: Embedder, cache: EmbeddingCache
    ) -> "LabIndex":
        chunks = _chunk(config, docs, embedder)
        raw = cache.embed_documents(embedder, [c.embed_text for c in chunks])
        matrix = np.asarray(raw, dtype=np.float32).reshape(len(chunks), -1)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        return cls(chunks, matrix / np.where(norms == 0, 1.0, norms), embedder)

    def search(self, query: str, top_k: int) -> list[LabHit]:
        vector = np.asarray(self.embedder.embed_query(query), dtype=np.float32)
        vector = vector / (np.linalg.norm(vector) or 1.0)
        scores = self.vectors @ vector
        order = np.argsort(-scores)[:top_k]
        return [
            LabHit(
                self.chunks[i].chunk_id,
                self.chunks[i].document,
                self.chunks[i].text,
                float(scores[i]),
            )
            for i in order
        ]


def _chunk(config: LabConfig, docs: list[LabDoc], embedder: Embedder) -> list[LabChunk]:
    chunks = []
    for doc in docs:
        if config.chunking == "legacy":
            for c in legacy_chunking.make_chunks(doc.extracted):
                chunks.append(
                    LabChunk(f"{doc.doc}:{c.ordinal}", doc.doc, c.ordinal, c.text, c.text)
                )
            continue
        drafts = make_chunks(
            doc.extracted,
            embedder.count_tokens,
            max_tokens=min(config.chunk_tokens, embedder.max_tokens - 2),
            overlap_tokens=config.overlap_tokens,
            reserve_heading_tokens=config.embed_headings,
        )
        for d in drafts:
            embed_text = d.embed_text(config.embed_headings)
            chunks.append(
                LabChunk(f"{doc.doc}:{d.ordinal}", doc.doc, d.ordinal, d.text, embed_text)
            )
    return chunks


def _record(item: Item, hits: list[LabHit], latency_s: float) -> dict:
    results = [
        {
            "rank": rank,
            "chunk_id": hit.chunk_id,
            "text": hit.text,
            "score": hit.score,
            "source": {"label": hit.document, "url": None, "page": None},
        }
        for rank, hit in enumerate(hits, start=1)
    ]
    search = {"query": item.standalone, "results": results, "latency_s": latency_s}
    return {
        "item_id": item.id,
        "corpus": item.corpus,
        "type": item.type,
        "search": search,
        "turns": [],
        "error": None,
    }


def run_config(
    config: LabConfig,
    items: list[Item],
    corpora: list[Corpus],
    load: Callable[[Corpus], list[LabDoc]],
    embedder: Embedder,
    cache: EmbeddingCache,
) -> dict:
    """Harness-shaped summary (see harness.report.summarize) for one configuration.

    Like a retrieval-only stack run: each answerable item's standalone question, top 10,
    unanswerable items skipped.
    """
    records = []
    for corpus in corpora:
        index = LabIndex.build(config, load(corpus), embedder, cache)
        for item in items:
            if item.corpus != corpus.name or item.type == "unanswerable":
                continue
            start = time.perf_counter()
            hits = index.search(item.standalone, TOP_K)
            records.append(_record(item, hits, time.perf_counter() - start))
    return summarize(records, {i.id: i for i in items}, corpora)
