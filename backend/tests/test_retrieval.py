import asyncio

import pytest
from bson import ObjectId

from app.core.config import settings
from app.ports import LexicalMatch, VectorMatch
from app.rag import retrieval
from app.rag.retrieval import retrieve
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
