"""LabIndex: chunk → embed → search, per corpus, in memory; run_config scores a configuration."""

import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from app.ingest.chunking import make_chunks
from app.ports import Embedder, Reranker
from app.rag.fusion import rrf_fuse
from app.rag.retrieval import join_passage, plan_windows

from harness.dataset import Corpus, Item
from harness.metrics import percentile, recall_at_k
from harness.report import summarize
from lab import legacy_chunking
from lab.bm25 import Bm25Index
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
    ordinal: int = 0


@dataclass(frozen=True)
class LabChunk:
    chunk_id: str
    document: str
    ordinal: int
    text: str
    embed_text: str
    rerank_text: str  # what a cross-encoder reads: the text under its heading path
    overlap_chars: int = 0


class LabIndex:
    def __init__(
        self,
        chunks: list[LabChunk],
        vectors: np.ndarray,
        embedder: Embedder,
        config: LabConfig,
        reranker: Reranker | None = None,
    ):
        self.chunks = chunks
        self.vectors = vectors
        self.embedder = embedder
        self.config = config
        self.reranker = reranker
        self.last_rerank_ms: float | None = None  # of the latest search that reranked
        self._row = {c.chunk_id: i for i, c in enumerate(chunks)}
        self._by_document: dict[str, list[LabChunk]] = {}
        for chunk in chunks:  # ordinals run 0, 1, 2, ... within a document
            self._by_document.setdefault(chunk.document, []).append(chunk)
        self._bm25 = (
            Bm25Index({c.chunk_id: c.text for c in chunks}, config.lexical)
            if config.lexical != "off"
            else None
        )

    @classmethod
    def build(
        cls,
        config: LabConfig,
        docs: list[LabDoc],
        embedder: Embedder,
        cache: EmbeddingCache,
        reranker: Reranker | None = None,
    ) -> "LabIndex":
        chunks = _chunk(config, docs, embedder)
        raw = cache.embed_documents(embedder, [c.embed_text for c in chunks])
        matrix = np.asarray(raw, dtype=np.float32).reshape(len(chunks), -1)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        return cls(chunks, matrix / np.where(norms == 0, 1.0, norms), embedder, config, reranker)

    def _retrieve(self, query: str, pool: int) -> list[tuple[int, float]]:
        """(row, score) best first: dense, or dense and BM25 fused with RRF."""
        vector = np.asarray(self.embedder.embed_query(query), dtype=np.float32)
        vector = vector / (np.linalg.norm(vector) or 1.0)
        scores = self.vectors @ vector
        by_score = np.argsort(-scores, kind="stable")
        if self._bm25 is None:
            return [(int(i), float(scores[i])) for i in by_score[:pool]]
        pool = max(self.config.candidates, pool)
        dense = [self.chunks[i].chunk_id for i in by_score[:pool]] if self.config.dense else []
        lexical = [chunk_id for chunk_id, _ in self._bm25.search(query, pool)]
        return [(self._row[chunk_id], score) for chunk_id, score in rrf_fuse([dense, lexical])]

    def search(self, query: str, top_k: int) -> list[LabHit]:
        window = max(self.config.rerank_candidates, top_k) if self.reranker else top_k
        ranked = self._retrieve(query, window)[:window]
        if self.reranker is not None:
            start = time.perf_counter()
            scores = self.reranker.rerank(query, [self.chunks[r].rerank_text for r, _ in ranked])
            self.last_rerank_ms = (time.perf_counter() - start) * 1000
            order = sorted(range(len(ranked)), key=lambda i: -scores[i])  # stable
            ranked = [(ranked[i][0], scores[i]) for i in order]
        return [self._hit(row, score) for row, score in ranked[:top_k]]

    def _hit(self, row: int, score: float) -> LabHit:
        chunk = self.chunks[row]
        return LabHit(chunk.chunk_id, chunk.document, chunk.text, score, chunk.ordinal)

    def context(self, query: str) -> list[str]:
        """The passages the prompt would hold: the top chunks, widened by the neighbour radius."""
        hits = self.search(query, self.config.context_chunks)
        if self.config.neighbour_radius <= 0:
            return [hit.text for hit in hits]
        windows = plan_windows(
            [(hit.document, 1, hit.ordinal) for hit in hits], self.config.neighbour_radius
        )
        passages = []
        for window in sorted(windows, key=lambda w: w.best):
            chunks = self._by_document[window.document_id][window.lo : window.hi + 1]
            rows = [{"text": c.text, "overlap_chars": c.overlap_chars} for c in chunks]
            passages.append(join_passage(rows))
        return passages


def _chunk(config: LabConfig, docs: list[LabDoc], embedder: Embedder) -> list[LabChunk]:
    chunks = []
    for doc in docs:
        if config.chunking == "legacy":
            for c in legacy_chunking.make_chunks(doc.extracted):
                chunks.append(
                    LabChunk(f"{doc.doc}:{c.ordinal}", doc.doc, c.ordinal, c.text, c.text, c.text)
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
                LabChunk(
                    f"{doc.doc}:{d.ordinal}",
                    doc.doc,
                    d.ordinal,
                    d.text,
                    embed_text,
                    d.embed_text(),
                    d.overlap_chars,
                )
            )
    return chunks


def _record(item: Item, hits: list[LabHit], latency_s: float, query: str | None = None) -> dict:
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
    search = {"query": query or item.standalone, "results": results, "latency_s": latency_s}
    return {
        "item_id": item.id,
        "corpus": item.corpus,
        "type": item.type,
        "search": search,
        "turns": [],
        "error": None,
    }


@dataclass(frozen=True)
class LabResult:
    summary: dict  # harness.report.summarize output
    extra: dict[str, float]  # lab-only metrics (latencies of single stages, context size, ...)


def run_config(
    config: LabConfig,
    items: list[Item],
    corpora: list[Corpus],
    load: Callable[[Corpus], list[LabDoc]],
    embedder: Embedder,
    cache: EmbeddingCache,
    reranker: Reranker | None = None,
) -> LabResult:
    """Harness-shaped summary (see harness.report.summarize) plus extra metrics for one config.

    Like a retrieval-only stack run: each answerable item's standalone question, top 10,
    unanswerable items skipped.
    """
    records = []
    embed_ms: list[float] = []
    rerank_ms: list[float] = []
    context_recall: list[float] = []
    context_tokens: list[int] = []
    for corpus in corpora:
        index = LabIndex.build(config, load(corpus), embedder, cache, reranker)
        for item in items:
            if item.corpus != corpus.name or item.type == "unanswerable":
                continue
            start = time.perf_counter()
            embedder.embed_query(item.standalone)
            embed_ms.append((time.perf_counter() - start) * 1000)
            start = time.perf_counter()
            hits = index.search(item.standalone, TOP_K)
            records.append(_record(item, hits, time.perf_counter() - start))
            if index.last_rerank_ms is not None:
                rerank_ms.append(index.last_rerank_ms)
            passages = index.context(item.standalone)
            quotes = [e.quote for e in item.evidence]
            context_recall.append(recall_at_k(passages, quotes, len(passages)))
            context_tokens.append(sum(embedder.count_tokens(p) for p in passages))
    summary = summarize(records, {i.id: i for i in items}, corpora)
    extra = {"embed_query_p95_ms": percentile(embed_ms, 95)} if embed_ms else {}
    if context_recall:
        extra["context_recall"] = sum(context_recall) / len(context_recall)
        extra["context_tokens"] = sum(context_tokens) / len(context_tokens)
    if rerank_ms:
        extra["rerank_p50_ms"] = percentile(rerank_ms, 50)
        extra["rerank_p95_ms"] = percentile(rerank_ms, 95)
    return LabResult(summary, extra)
