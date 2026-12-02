"""Dense retrieval: Pinecone returns chunk IDs, MongoDB supplies the text (D2).

A chunk is served only if its document exists, isn't being deleted, and the chunk belongs to
the document's `active_version`. That makes re-ingestion and deletion invisible to readers.
"""

import asyncio
import logging
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import TypedDict

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app import telemetry
from app.container import Services
from app.core.config import settings
from app.rag.fusion import rrf_fuse

logger = logging.getLogger(__name__)

SEARCH_TIMEOUT_S = 10.0
RERANK_TIMEOUT_S = 5.0  # reranking is an upgrade: a slow model must not hold a request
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
    version: int = 0
    ordinal: int = 0


@dataclass
class TraceCandidate:
    """One chunk of the candidate window. Ranks are 1-based positions in each side's own list;
    `fused_score` is the RRF score (hybrid) or the dense score (dense mode)."""

    chunk_id: str
    document_id: str
    dense_rank: int | None
    lexical_rank: int | None
    fused_score: float | None
    rerank_score: float | None
    final_rank: int | None


@dataclass
class RetrievalTrace:
    """What one retrieval did, for the trace API. Pass one to `retrieve` to have it filled in.

    `timings` are milliseconds (`embed`, `dense`, `lexical`, `fuse`, `fetch`, `rerank`; the
    sides of a hybrid search overlap). `candidates` are the chunks that survived the version and
    deleting filter (at most the rerank window): the returned ones in final order, then the rest.
    """

    timings: dict[str, float] = field(default_factory=dict)
    candidates: list[TraceCandidate] = field(default_factory=list)
    mode: str = "dense"
    # Stages that did not finish normally: `timeout`, `cancelled` or `error` (a stage not listed
    # here ran fine). Only the stage spans of telemetry read it; it is not stored.
    stage_errors: dict[str, str] = field(default_factory=dict)


def _ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000


@contextmanager
def _stage(trace: RetrievalTrace | None, name: str) -> Iterator[None]:
    """Time a stage into `trace.timings` even when it is cut short, and say how it ended."""
    start = time.perf_counter()
    try:
        yield
    except asyncio.CancelledError:  # also what a timeout does to the stage it interrupts
        _stage_failed(trace, name, "cancelled")
        raise
    except TimeoutError:
        _stage_failed(trace, name, "timeout")
        raise
    except Exception:
        _stage_failed(trace, name, "error")
        raise
    finally:
        if trace is not None:
            trace.timings[name] = _ms(start)


def _stage_failed(trace: RetrievalTrace | None, name: str, how: str) -> None:
    if trace is not None:
        trace.stage_errors[name] = how


def rerank_text(chunk: RetrievedChunk) -> str:
    """What the cross-encoder reads: the text under its heading path."""
    if chunk.heading_path:
        return f"{' > '.join(chunk.heading_path)}\n\n{chunk.text}"
    return chunk.text


def source_for(doc: dict, page: int | None) -> Source:
    """v1's labels: the URL for web pages, `filename` or `filename (page N)` for uploads, the
    repository path linked to its page for Git files."""
    if doc.get("kind") == "url":
        return Source(label=doc["uri"], url=doc["uri"], page=None)
    if doc.get("kind") == "git":
        return Source(label=doc["filename"], url=doc.get("display_url"), page=None)
    name = doc.get("filename") or "Unknown"
    return Source(label=f"{name} (page {page})" if page else name, url=None, page=page)


def _stage_layout(timings: dict[str, float]) -> list[tuple[str, float, float]]:
    """(stage, offset ms from the start, duration ms) for the retrieval stages that ran. Only
    durations are measured: `embed` then `dense` run in sequence, `lexical` beside them, then
    `fuse`, `fetch` and `rerank` one after the other."""
    embed, dense, lexical = (timings.get(k) for k in ("embed", "dense", "lexical"))
    layout = []
    if embed is not None:
        layout.append(("embed", 0.0, embed))
    if dense is not None:
        layout.append(("dense", embed or 0.0, dense))
    if lexical is not None:
        layout.append(("lexical", 0.0, lexical))
    cursor = max((embed or 0.0) + (dense or 0.0), lexical or 0.0)
    for stage in ("fuse", "fetch", "rerank"):
        if stage in timings:
            layout.append((stage, cursor, timings[stage]))
            cursor += timings[stage]
    return layout


async def retrieve(
    db: AsyncDatabase,
    services: Services,
    project_id: str,
    query: str,
    top_k: int,
    trace: RetrievalTrace | None = None,
) -> list[RetrievedChunk]:
    """Best chunks for `query`, best first. Raises TimeoutError if the vector store is slow.

    With a `trace`, records timings and the candidate window; without one nothing is recorded
    (unless telemetry is on, which keeps the timings to make the stage spans)."""
    if not telemetry.enabled():
        return await _retrieve(db, services, project_id, query, top_k, trace)
    own = trace if trace is not None else RetrievalTrace()
    started_ns, started = time.time_ns(), time.perf_counter()
    outcome = "ok"
    with telemetry.span("retrieval", project_id=project_id) as span:
        try:
            chunks = await _retrieve(db, services, project_id, query, top_k, own)
            span.set(count=len(chunks))
            return chunks
        except BaseException as exc:
            outcome = "error"
            if isinstance(exc, TimeoutError):  # a search timeout cancels the stage it cut off
                for stage, how in own.stage_errors.items():
                    if how == "cancelled":
                        own.stage_errors[stage] = "timeout"
            raise
        finally:
            for stage, offset, duration in _stage_layout(own.timings):
                how = own.stage_errors.get(stage)
                telemetry.emit(
                    "retrieval.stage",
                    started_ns + int(offset * 1_000_000),
                    duration,
                    failed=how is not None,
                    stage=stage,
                    outcome=how or "ok",
                )
            elapsed = _ms(started)
            span.set(duration_ms=round(elapsed, 3), outcome=outcome)
            telemetry.record("retrieval.duration", elapsed, outcome=outcome)


async def _retrieve(
    db: AsyncDatabase,
    services: Services,
    project_id: str,
    query: str,
    top_k: int,
    trace: RetrievalTrace | None,
) -> list[RetrievedChunk]:
    hybrid = settings.RETRIEVAL_MODE == "hybrid"
    timings = trace.timings if trace is not None else {}
    if trace is not None:
        trace.mode = "hybrid" if hybrid else "dense"
    # Over-fetch: some candidates may belong to replaced versions and get dropped below.
    window = max(settings.RERANK_CANDIDATES, top_k) if services.reranker else top_k
    candidates = min(window * 2, MAX_CANDIDATES)
    if hybrid:
        candidates = max(settings.RETRIEVAL_CANDIDATES, candidates)

    async def dense_search():
        with _stage(trace, "embed"):
            vector = await asyncio.to_thread(services.embedder.embed_query, query)
        with _stage(trace, "dense"):
            return await asyncio.to_thread(services.vectors.query, project_id, vector, candidates)

    async def lexical_search() -> list[str]:
        """Lexical hits are a bonus: if mongot fails, answer from the dense side alone."""
        start = time.perf_counter()
        try:
            hits = await asyncio.wait_for(
                services.lexical(db).search(project_id, query, candidates), timeout=SEARCH_TIMEOUT_S
            )
        except Exception as exc:
            logger.warning(
                "lexical search failed, using dense results only: %s", type(exc).__name__
            )
            _stage_failed(trace, "lexical", "timeout" if isinstance(exc, TimeoutError) else "error")
            return []
        finally:
            timings["lexical"] = _ms(start)
        return [h.chunk_id for h in hits]

    dense_task = asyncio.wait_for(dense_search(), timeout=SEARCH_TIMEOUT_S)
    lexical_ids: list[str] = []
    if hybrid:
        dense, lexical_ids = await asyncio.gather(dense_task, lexical_search())
        start = time.perf_counter()
        ranked = rrf_fuse([[m.id for m in dense], lexical_ids])
        timings["fuse"] = _ms(start)
    else:
        dense = await dense_task
        ranked = [(m.id, m.score) for m in dense]
    if not ranked:
        return []

    start = time.perf_counter()
    chunks = {
        c["_id"]: c
        async for c in db.chunks.find(
            {"_id": {"$in": [chunk_id for chunk_id, _ in ranked]}, "project_id": project_id}
        )
    }
    doc_ids = {ObjectId(c["document_id"]) for c in chunks.values()}
    docs = {str(d["_id"]): d async for d in db.documents.find({"_id": {"$in": list(doc_ids)}})}
    timings["fetch"] = _ms(start)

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
                version=chunk["version"],
                ordinal=chunk["ordinal"],
            )
        )
        if len(results) == window:
            break
    if trace is not None:
        dense_ranks = {m.id: n for n, m in enumerate(dense, start=1)}
        lexical_ranks = {chunk_id: n for n, chunk_id in enumerate(lexical_ids, start=1)}
        trace.candidates = [
            TraceCandidate(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                dense_rank=dense_ranks.get(c.chunk_id),
                lexical_rank=lexical_ranks.get(c.chunk_id),
                fused_score=c.score,
                rerank_score=None,
                final_rank=None,
            )
            for c in results
        ]
    if services.reranker is None:
        if trace is not None:
            for rank, candidate in enumerate(trace.candidates, start=1):
                candidate.final_rank = rank
        return results
    return await _rerank(services, query, results, top_k, trace)


async def _rerank(
    services: Services,
    query: str,
    candidates: list[RetrievedChunk],
    top_k: int,
    trace: RetrievalTrace | None = None,
) -> list[RetrievedChunk]:
    """Reorder by cross-encoder score (ties keep the retrieval order). A failing model must not
    take search down: keep the retrieval order."""
    start = time.perf_counter()
    try:
        scores = await asyncio.wait_for(
            asyncio.to_thread(
                services.reranker.rerank, query, [rerank_text(c) for c in candidates]
            ),
            timeout=RERANK_TIMEOUT_S,
        )
    except asyncio.CancelledError:
        _stage_failed(trace, "rerank", "cancelled")
        if trace is not None:
            trace.timings["rerank"] = _ms(start)
        raise
    except Exception as exc:
        logger.warning("reranking failed, keeping retrieval order: %s", type(exc).__name__)
        _stage_failed(trace, "rerank", "timeout" if isinstance(exc, TimeoutError) else "error")
        if trace is not None:
            trace.timings["rerank"] = _ms(start)
            _trace_order(trace, list(range(len(candidates))), top_k, None)
        return candidates[:top_k]
    order = sorted(range(len(candidates)), key=lambda i: -scores[i])  # sorted() is stable
    if trace is not None:
        trace.timings["rerank"] = _ms(start)
        _trace_order(trace, order, top_k, scores)
    return [replace(candidates[i], score=scores[i]) for i in order[:top_k]]


def _trace_order(
    trace: RetrievalTrace, order: list[int], top_k: int, scores: Sequence[float] | None
) -> None:
    """Candidates (still in retrieval order) rearranged: the returned ones in final order first,
    then the rest in retrieval order."""
    returned = set(order[:top_k])
    for rank, index in enumerate(order[:top_k], start=1):
        trace.candidates[index].final_rank = rank
    if scores is not None:
        for index, candidate in enumerate(trace.candidates):
            candidate.rerank_score = scores[index]
    rest = [i for i in range(len(trace.candidates)) if i not in returned]
    trace.candidates = [trace.candidates[i] for i in order[:top_k] + rest]


@dataclass
class Window:
    """A run of chunk ordinals of one document version, widened around one or more hits."""

    document_id: str
    version: int
    lo: int
    hi: int
    best: int  # position of the best-ranked hit it contains


def plan_windows(hits: Sequence[tuple[str, int, int]], radius: int) -> list[Window]:
    """Windows for hits given best first as (document_id, version, ordinal): each hit widened by
    `radius` ordinals, and windows of the same document version that touch or overlap merged
    (a hit between two windows joins them). Returned best first."""
    spans: dict[tuple[str, int], list[tuple[int, int, int]]] = {}
    for position, (document_id, version, ordinal) in enumerate(hits):
        spans.setdefault((document_id, version), []).append(
            (max(ordinal - radius, 0), ordinal + radius, position)
        )
    windows: list[Window] = []
    for (document_id, version), group in spans.items():
        current: Window | None = None
        for lo, hi, position in sorted(group):
            if current is not None and lo <= current.hi + 1:
                current.hi = max(current.hi, hi)
                current.best = min(current.best, position)
            else:
                current = Window(document_id, version, lo, hi, position)
                windows.append(current)
    return sorted(windows, key=lambda w: w.best)


def join_passage(rows: Sequence[dict]) -> str:
    """Chunk rows in ordinal order as one text. A chunk repeats `overlap_chars` characters of its
    predecessor: they are not said twice."""
    parts = [row["text"][row.get("overlap_chars", 0) if n else 0 :] for n, row in enumerate(rows)]
    return "\n\n".join(parts)


async def expand_with_neighbours(
    db: AsyncDatabase, chunks: list[RetrievedChunk], radius: int
) -> list[RetrievedChunk]:
    """Widen each hit with the `radius` chunks before and after it, from the same document and
    version. Windows of one document that touch or overlap become one passage, kept at the
    position (and under the chunk ID) of its best-ranked hit. A passage whose document was
    deleted or re-ingested meanwhile is dropped."""
    if radius <= 0 or not chunks:
        return chunks
    windows = plan_windows([(c.document_id, c.version, c.ordinal) for c in chunks], radius)
    doc_ids = [ObjectId(w.document_id) for w in windows]
    docs = {str(d["_id"]): d async for d in db.documents.find({"_id": {"$in": doc_ids}})}
    passages: list[RetrievedChunk] = []
    for window in sorted(windows, key=lambda w: w.best):
        doc = docs.get(window.document_id)
        if (
            doc is None
            or doc["status"] == "deleting"
            or doc.get("active_version") != window.version
        ):
            continue
        rows = [
            row
            async for row in db.chunks.find(
                {
                    "document_id": window.document_id,
                    "version": window.version,
                    "ordinal": {"$gte": window.lo, "$lte": window.hi},
                }
            ).sort("ordinal", 1)
        ]
        if rows:  # the chunks may have been replaced since the hit: never send an empty passage
            passages.append(replace(chunks[window.best], text=join_passage(rows)))
    return passages
