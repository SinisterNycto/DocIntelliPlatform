import asyncio

import pytest
from bson import ObjectId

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
