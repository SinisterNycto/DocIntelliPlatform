import asyncio
from dataclasses import replace

import pytest
from bson import ObjectId

from app.core.config import settings
from app.ports import LexicalMatch, VectorMatch
from app.rag import retrieval
from app.rag.retrieval import RetrievalTrace, expand_with_neighbours, plan_windows, retrieve
from tests.fakes.reranker import IdentityReranker
from tests.seed import add_chunks, seed_document

P = "p1"


async def test_retrieve_returns_text_from_mongo(db, services):
    doc_id = await seed_document(db, services, P, ["Retries are configured on the transport."])

    hits = await retrieve(db, services, P, "how are retries configured", top_k=3)

    assert [h.text for h in hits] == ["Retries are configured on the transport."]
    assert hits[0].chunk_id == f"{doc_id}:1:0"
    assert hits[0].document_id == doc_id
    record = services.vectors.namespaces[P][hits[0].chunk_id]
    assert "text" not in record.metadata


async def test_retrieve_drops_inactive_versions(db, services):
    doc_id = await seed_document(db, services, P, ["old retry text"], version=2, active_version=2)
    await add_chunks(db, services, P, doc_id, 1, ["old retry text v1"])

    hits = await retrieve(db, services, P, "retry text", top_k=5)

    assert [h.chunk_id for h in hits] == [f"{doc_id}:2:0"]


async def test_retrieve_serves_active_version_while_reingesting(db, services):
    doc_id = await seed_document(db, services, P, ["live retry text"])
    await db.documents.update_one(
        {"_id": ObjectId(doc_id)}, {"$set": {"version": 2, "status": "embedding"}}
    )
    await add_chunks(db, services, P, doc_id, 2, ["half written retry text"])

    hits = await retrieve(db, services, P, "retry text", top_k=5)

    assert [h.chunk_id for h in hits] == [f"{doc_id}:1:0"]


async def test_retrieve_drops_deleting_documents(db, services):
    await seed_document(db, services, P, ["retry text"], status="deleting")

    assert await retrieve(db, services, P, "retry text", top_k=5) == []


async def test_retrieve_overfetches_to_fill_top_k(db, services):
    stale = await seed_document(
        db,
        services,
        P,
        ["retry policy", "retry policy"],
        uri="https://x.dev/stale",
        version=2,
        active_version=2,
    )
    await db.chunks.delete_many({"document_id": stale, "version": 2})
    services.vectors.delete_ids(P, [f"{stale}:2:0", f"{stale}:2:1"])
    await add_chunks(db, services, P, stale, 1, ["retry policy", "retry policy"])
    fresh = await seed_document(
        db, services, P, ["retry policy details", "retry policy notes"], uri="https://x.dev/fresh"
    )

    hits = await retrieve(db, services, P, "retry policy", top_k=2)

    assert [h.document_id for h in hits] == [fresh, fresh]


async def test_source_labels_match_v1(db, services):
    await seed_document(db, services, P, ["web retry text"], uri="https://x.dev/a")
    await seed_document(
        db,
        services,
        P,
        [("manual retry text", 3)],
        kind="upload",
        uri="upload:manual.pdf",
        filename="manual.pdf",
    )

    hits = {h.text: h.source for h in await retrieve(db, services, P, "retry text", top_k=5)}

    assert hits["web retry text"] == {
        "label": "https://x.dev/a",
        "url": "https://x.dev/a",
        "page": None,
    }
    assert hits["manual retry text"] == {"label": "manual.pdf (page 3)", "url": None, "page": 3}


async def test_git_documents_are_labelled_with_their_path_and_link(db, services):
    await seed_document(
        db,
        services,
        P,
        ["git retry text"],
        kind="git",
        uri="git:s1:docs/retries.md",
        filename="o/r/docs/retries.md",
        display_url="https://github.com/o/r/blob/main/docs/retries.md",
    )

    hits = await retrieve(db, services, P, "git retry text", top_k=1)

    assert hits[0].source == {
        "label": "o/r/docs/retries.md",
        "url": "https://github.com/o/r/blob/main/docs/retries.md",
        "page": None,
    }


async def test_retrieve_ignores_other_projects(db, services):
    other = str(ObjectId())
    await seed_document(db, services, other, ["retry text"])

    assert await retrieve(db, services, P, "retry text", top_k=5) == []


async def test_retrieve_times_out(db, services, monkeypatch):
    monkeypatch.setattr(retrieval, "SEARCH_TIMEOUT_S", 0.05)

    def slow(text):
        import time

        time.sleep(0.2)
        return [0.0] * services.embedder.dim

    monkeypatch.setattr(services.embedder, "embed_query", slow)

    with pytest.raises(TimeoutError):
        await retrieve(db, services, P, "anything", top_k=5)
    await asyncio.sleep(0.2)  # let the worker thread finish before the loop moves on


class _RankedVectors:
    """A vector index that answers with a fixed ranking, whatever the query."""

    def __init__(self, ids):
        self.ids = ids

    def query(self, namespace, vector, top_k, filter=None):
        return [VectorMatch(i, 1 - n / 100) for n, i in enumerate(self.ids[:top_k])]


class _RankedLexical:
    def __init__(self, ids=(), error=None):
        self.ids, self.error = list(ids), error

    async def search(self, project_id, query, top_k):
        if self.error:
            raise self.error
        return [LexicalMatch(i, 10.0 - n) for n, i in enumerate(self.ids[:top_k])]


@pytest.fixture
def hybrid(monkeypatch):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "hybrid")


async def _six_chunks(db, services):
    texts = [f"chunk number {n}" for n in range(6)]
    doc_id = await seed_document(db, services, P, texts)
    return [f"{doc_id}:1:{n}" for n in range(6)]


async def test_dense_mode_does_not_surface_a_lexical_only_hit(db, services):
    ids = await _six_chunks(db, services)
    services.vectors = _RankedVectors(ids)
    services.lexical = lambda _db: _RankedLexical([ids[5]])

    hits = await retrieve(db, services, P, "anything", top_k=3)

    assert [h.chunk_id for h in hits] == ids[:3]


async def test_hybrid_surfaces_lexical_only_hit(db, services, hybrid):
    ids = await _six_chunks(db, services)
    services.vectors = _RankedVectors(ids)  # dense ranks ids[5] last
    services.lexical = lambda _db: _RankedLexical([ids[5]])  # lexical ranks it first

    hits = await retrieve(db, services, P, "anything", top_k=3)

    assert hits[0].chunk_id == ids[5]
    assert [h.chunk_id for h in hits[1:]] == ids[:2]
    assert hits[0].score == 1 / 66 + 1 / 61  # the fused RRF score


async def test_hybrid_drops_stale_versions_from_both_sides(db, services, hybrid):
    doc_id = await seed_document(db, services, P, ["new text"], version=2, active_version=2)
    await add_chunks(db, services, P, doc_id, 1, ["old text"])
    new, old = f"{doc_id}:2:0", f"{doc_id}:1:0"
    services.vectors = _RankedVectors([old, new])
    services.lexical = lambda _db: _RankedLexical([old])

    hits = await retrieve(db, services, P, "text", top_k=5)

    assert [h.chunk_id for h in hits] == [new]


async def test_hybrid_falls_back_to_dense_when_lexical_raises(db, services, hybrid):
    ids = await _six_chunks(db, services)
    services.vectors = _RankedVectors(ids)
    services.lexical = lambda _db: _RankedLexical(error=RuntimeError("mongot is down"))

    hits = await retrieve(db, services, P, "anything", top_k=3)

    assert [h.chunk_id for h in hits] == ids[:3]


async def test_hybrid_falls_back_to_dense_when_lexical_times_out(db, services, hybrid, monkeypatch):
    monkeypatch.setattr(retrieval, "SEARCH_TIMEOUT_S", 0.05)

    class Slow:
        async def search(self, project_id, query, top_k):
            await asyncio.sleep(1)

    ids = await _six_chunks(db, services)
    services.vectors = _RankedVectors(ids)
    services.lexical = lambda _db: Slow()

    hits = await retrieve(db, services, P, "anything", top_k=3)

    assert [h.chunk_id for h in hits] == ids[:3]


async def test_hybrid_ignores_a_query_with_no_terms(db, services, hybrid):
    await seed_document(db, services, P, ["retry text about transports"])

    hits = await retrieve(db, services, P, "???", top_k=3)  # the real fake finds no terms

    assert len(hits) == 1


class _KeywordReranker:
    """Scores a text by whether it holds the keyword; records what it was asked to score."""

    id = "fake/keyword"

    def __init__(self, keyword="needle", error=None):
        self.keyword, self.error, self.seen = keyword, error, []

    def rerank(self, query, texts):
        self.seen.append(list(texts))
        if self.error:
            raise self.error
        return [1.0 if self.keyword in t else 0.0 for t in texts]


async def _chunks_with_a_needle(db, services, count=6, needle_at=5):
    texts = [f"chunk number {n}" + (" needle" if n == needle_at else "") for n in range(count)]
    doc_id = await seed_document(db, services, P, texts)
    return [f"{doc_id}:1:{n}" for n in range(count)]


async def test_rerank_reorders_candidates(db, services):
    ids = await _chunks_with_a_needle(db, services)
    services.vectors = _RankedVectors(ids)
    services.reranker = _KeywordReranker()

    hits = await retrieve(db, services, P, "anything", top_k=3)

    assert hits[0].chunk_id == ids[5]  # dense ranked it last; the reranker moved it up
    assert [h.chunk_id for h in hits[1:]] == ids[:2]  # ties keep the fused order
    assert hits[0].score == 1.0  # the rerank score replaces the retrieval score


async def test_rerank_only_scores_the_candidate_window(db, services, monkeypatch):
    monkeypatch.setattr(settings, "RERANK_CANDIDATES", 30)
    ids = await _chunks_with_a_needle(db, services, count=40, needle_at=35)
    services.vectors = _RankedVectors(ids)
    services.reranker = _KeywordReranker()

    hits = await retrieve(db, services, P, "anything", top_k=5)

    assert len(services.reranker.seen[0]) == 30
    assert ids[35] not in [h.chunk_id for h in hits]  # outside the window: never promoted


async def test_rerank_failure_keeps_the_retrieval_order(db, services):
    ids = await _chunks_with_a_needle(db, services)
    services.vectors = _RankedVectors(ids)
    services.reranker = _KeywordReranker(error=RuntimeError("model failed"))

    hits = await retrieve(db, services, P, "anything", top_k=3)

    assert [h.chunk_id for h in hits] == ids[:3]


async def test_no_reranker_means_no_reranking(db, services):
    ids = await _chunks_with_a_needle(db, services)
    services.vectors = _RankedVectors(ids)

    hits = await retrieve(db, services, P, "anything", top_k=3)

    assert services.reranker is None
    assert [h.chunk_id for h in hits] == ids[:3]


def test_rerank_text_prefixes_the_heading_path():
    chunk = retrieval.RetrievedChunk(
        chunk_id="c",
        document_id="d",
        text="body",
        score=0.0,
        source={"label": "x", "url": None, "page": None},
        heading_path=("A", "B"),
    )

    assert retrieval.rerank_text(chunk) == "A > B\n\nbody"
    assert retrieval.rerank_text(replace(chunk, heading_path=())) == "body"


async def _seven(db, services, **kwargs):
    doc_id = await seed_document(db, services, P, [f"t{n}" for n in range(7)], **kwargs)
    return doc_id, [f"{doc_id}:1:{n}" for n in range(7)]


async def _hits(db, services, ids, order):
    services.vectors = _RankedVectors([ids[n] for n in order])
    return await retrieve(db, services, P, "q", top_k=len(order))


async def test_neighbours_add_adjacent_chunks(db, services):
    _, ids = await _seven(db, services)
    hits = await _hits(db, services, ids, [3])

    passages = await expand_with_neighbours(db, hits, radius=1)

    assert [p.text for p in passages] == ["t2\n\nt3\n\nt4"]
    assert passages[0].chunk_id == ids[3]  # still names the hit chunk, for citations


async def test_radius_zero_changes_nothing(db, services):
    _, ids = await _seven(db, services)
    hits = await _hits(db, services, ids, [3])

    assert await expand_with_neighbours(db, hits, radius=0) == hits


async def test_adjacent_hits_merge_into_one_passage_at_the_best_hits_rank(db, services):
    doc_id, ids = await _seven(db, services)
    other = await seed_document(db, services, P, ["other"], uri="https://x.dev/other")
    services.vectors = _RankedVectors([ids[4], f"{other}:1:0", ids[3]])
    hits = await retrieve(db, services, P, "q", top_k=3)

    passages = await expand_with_neighbours(db, hits, radius=1)

    assert [p.text for p in passages] == ["t2\n\nt3\n\nt4\n\nt5", "other"]
    assert passages[0].chunk_id == ids[4]  # the better-ranked of the two hits


async def test_neighbours_stop_at_document_edges(db, services):
    _, ids = await _seven(db, services)
    hits = await _hits(db, services, ids, [0, 6])

    passages = await expand_with_neighbours(db, hits, radius=2)

    assert [p.text for p in passages] == ["t0\n\nt1\n\nt2", "t4\n\nt5\n\nt6"]


async def test_neighbours_never_cross_documents_or_versions(db, services):
    doc_id, ids = await _seven(db, services, version=2, active_version=2)
    ids = [i.replace(":1:", ":2:") for i in ids]
    await add_chunks(db, services, P, doc_id, 1, [f"old{n}" for n in range(7)])
    await seed_document(db, services, P, [f"other{n}" for n in range(7)], uri="https://x.dev/other")
    hits = await _hits(db, services, ids, [3])

    passages = await expand_with_neighbours(db, hits, radius=1)

    assert [p.text for p in passages] == ["t2\n\nt3\n\nt4"]


async def test_neighbours_skip_a_document_deleted_meanwhile(db, services):
    doc_id, ids = await _seven(db, services)
    hits = await _hits(db, services, ids, [3])
    await db.documents.update_one({"_id": ObjectId(doc_id)}, {"$set": {"status": "deleting"}})

    assert await expand_with_neighbours(db, hits, radius=1) == []


async def test_overlap_prefix_is_not_duplicated_when_merging(db, services):
    doc_id = await seed_document(db, services, P, ["alpha\n\nt3x", "t3x\n\nbeta"])
    await db.chunks.update_one({"_id": f"{doc_id}:1:1"}, {"$set": {"overlap_chars": 5}})
    hits = await _hits(db, services, [f"{doc_id}:1:0", f"{doc_id}:1:1"], [0])

    passages = await expand_with_neighbours(db, hits, radius=1)

    assert [p.text for p in passages] == ["alpha\n\nt3x\n\nbeta"]


async def test_a_hanging_reranker_is_abandoned(db, services, monkeypatch):
    monkeypatch.setattr(retrieval, "RERANK_TIMEOUT_S", 0.05)

    class Hanging:
        id = "fake/hanging"

        def rerank(self, query, texts):
            import time

            time.sleep(0.3)
            return [0.0] * len(texts)

    ids = await _chunks_with_a_needle(db, services)
    services.vectors = _RankedVectors(ids)
    services.reranker = Hanging()

    hits = await retrieve(db, services, P, "anything", top_k=3)

    assert [h.chunk_id for h in hits] == ids[:3]  # fell back to the retrieval order
    await asyncio.sleep(0.3)  # let the worker thread finish before the loop moves on


def test_a_hit_that_bridges_two_windows_merges_them():
    windows = plan_windows([("d", 1, 2), ("d", 1, 6), ("d", 1, 4)], radius=1)

    assert [(w.lo, w.hi, w.best) for w in windows] == [(1, 7, 0)]


def test_windows_of_other_documents_or_versions_stay_apart():
    windows = plan_windows([("d", 1, 3), ("e", 1, 3), ("d", 2, 3)], radius=1)

    assert len(windows) == 3


async def test_every_chunk_appears_once_across_passages(db, services):
    _, ids = await _seven(db, services)
    hits = await _hits(db, services, ids, [1, 5, 3])

    passages = await expand_with_neighbours(db, hits, radius=1)

    assert [p.text for p in passages] == ["t0\n\nt1\n\nt2\n\nt3\n\nt4\n\nt5\n\nt6"]


async def test_a_passage_whose_chunks_vanished_is_dropped(db, services):
    doc_id, ids = await _seven(db, services)
    hits = await _hits(db, services, ids, [3])
    await db.chunks.delete_many({"document_id": doc_id})

    assert await expand_with_neighbours(db, hits, radius=1) == []


# --- retrieval trace -------------------------------------------------------------------------


async def test_retrieve_records_trace_hybrid(db, services, hybrid):
    ids = await _six_chunks(db, services)
    other = await seed_document(
        db, services, P, ["another document entirely"], uri="https://x.dev/other"
    )
    services.vectors = _RankedVectors(ids + [f"{other}:1:0"])
    services.lexical = lambda _db: _RankedLexical([ids[5], f"{other}:1:0"])
    services.reranker = IdentityReranker()
    trace = RetrievalTrace()

    hits = await retrieve(db, services, P, "anything", top_k=3, trace=trace)

    assert trace.mode == "hybrid"
    assert set(trace.timings) == {"embed", "dense", "lexical", "fuse", "fetch", "rerank"}
    assert all(ms >= 0 for ms in trace.timings.values())
    assert all(c.dense_rank or c.lexical_rank for c in trace.candidates)
    assert all(c.fused_score is not None and c.rerank_score is not None for c in trace.candidates)
    final = [c for c in trace.candidates if c.final_rank is not None]
    assert [c.final_rank for c in final] == [1, 2, 3]
    assert [c.chunk_id for c in final] == [h.chunk_id for h in hits]
    assert trace.candidates[:3] == final  # the returned chunks come first, the rest after
    assert len(trace.candidates) == 7
    top = trace.candidates[0]
    assert (top.chunk_id, top.dense_rank, top.lexical_rank) == (ids[5], 6, 1)
    assert all(c.document_id for c in trace.candidates)


async def test_retrieve_trace_dense_mode_has_no_lexical_side(db, services):
    ids = await _six_chunks(db, services)
    services.vectors = _RankedVectors(ids)
    trace = RetrievalTrace()

    await retrieve(db, services, P, "anything", top_k=3, trace=trace)

    assert trace.mode == "dense"
    assert set(trace.timings) == {"embed", "dense", "fetch"}
    assert all(c.lexical_rank is None for c in trace.candidates)
    assert [c.dense_rank for c in trace.candidates] == [1, 2, 3]
    assert [c.fused_score for c in trace.candidates] == [1.0, 0.99, 0.98]  # the dense score
    assert all(c.rerank_score is None for c in trace.candidates)


async def test_retrieve_trace_skips_dropped_versions(db, services, hybrid):
    doc_id = await seed_document(db, services, P, ["new text"], version=2, active_version=2)
    await add_chunks(db, services, P, doc_id, 1, ["old text"])
    new, old = f"{doc_id}:2:0", f"{doc_id}:1:0"
    services.vectors = _RankedVectors([old, new])
    services.lexical = lambda _db: _RankedLexical([old])
    trace = RetrievalTrace()

    await retrieve(db, services, P, "text", top_k=5, trace=trace)

    assert [c.chunk_id for c in trace.candidates] == [new]
    assert trace.candidates[0].dense_rank == 2  # ranks are positions in each side's own list


async def test_retrieve_trace_marks_a_failed_rerank(db, services):
    ids = await _chunks_with_a_needle(db, services)
    services.vectors = _RankedVectors(ids)
    services.reranker = _KeywordReranker(error=RuntimeError("model failed"))
    trace = RetrievalTrace()

    hits = await retrieve(db, services, P, "anything", top_k=3, trace=trace)

    assert [h.chunk_id for h in hits] == ids[:3]
    assert all(c.rerank_score is None for c in trace.candidates)
    assert [c.final_rank for c in trace.candidates if c.final_rank] == [1, 2, 3]


async def test_retrieve_without_trace_unchanged(db, services, hybrid):
    ids = await _chunks_with_a_needle(db, services)
    services.vectors = _RankedVectors(ids)
    services.reranker = _KeywordReranker()

    plain = await retrieve(db, services, P, "anything", top_k=3)
    traced = await retrieve(db, services, P, "anything", top_k=3, trace=RetrievalTrace())

    assert plain == traced
