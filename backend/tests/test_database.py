import uuid

import pytest
from pymongo.asynchronous.database import AsyncDatabase

from app.core import database
from app.core.config import settings


async def test_db_roundtrip(mongo_url, monkeypatch):
    monkeypatch.setattr(settings, "MONGODB_URI", mongo_url)
    monkeypatch.setattr(settings, "DATABASE_NAME", f"test_{uuid.uuid4().hex}")
    database.get_client.cache_clear()
    try:
        db = database.get_db()
        assert isinstance(db, AsyncDatabase)
        await db.projects.insert_one({"name": "roundtrip", "user_id": "u1"})
        found = await db.projects.find_one({"name": "roundtrip"})
        assert found["user_id"] == "u1"
        await database.get_client().drop_database(settings.DATABASE_NAME)
    finally:
        await database.get_client().close()
        database.get_client.cache_clear()


async def test_init_db_creates_query_indexes(db):
    await database.init_db(db)

    project_keys = [list(i["key"]) for i in (await db.projects.index_information()).values()]
    message_keys = [list(i["key"]) for i in (await db.messages.index_information()).values()]
    document_keys = [list(i["key"]) for i in (await db.documents.index_information()).values()]
    assert [("user_id", 1), ("created_at", -1)] in project_keys
    assert [("project_id", 1), ("created_at", 1)] in message_keys
    assert [("project_id", 1)] in document_keys
    assert [("project_id", 1), ("status", 1)] in document_keys
    assert [("status", 1), ("status_changed_at", 1)] in document_keys
    chunk_keys = [list(i["key"]) for i in (await db.chunks.index_information()).values()]
    assert [("document_id", 1), ("version", 1)] in chunk_keys
    assert [("project_id", 1)] in chunk_keys


async def test_document_uri_is_unique_per_project_but_legacy_rows_are_fine(db):
    from pymongo.errors import DuplicateKeyError

    await database.init_db(db)
    await db.documents.insert_many([{"project_id": "p1"}, {"project_id": "p1"}])  # v1 rows
    await db.documents.insert_one({"project_id": "p1", "uri": "https://x.dev/a"})

    with pytest.raises(DuplicateKeyError):
        await db.documents.insert_one({"project_id": "p1", "uri": "https://x.dev/a"})
    assert "study_notes" not in await db.list_collection_names()


async def _keys(coll):
    return {name: info for name, info in (await coll.index_information()).items()}


def _by_key(indexes, key):
    matches = [i for i in indexes.values() if list(i["key"]) == key]
    assert matches, f"no index on {key}"
    return matches[0]


async def test_init_db_creates_phase5_indexes(db):
    threads = await _keys(db.threads)
    assert _by_key(threads, [("project_id", 1), ("user_id", 1), ("updated_at", -1), ("_id", -1)])
    migrated = _by_key(threads, [("project_id", 1), ("migrated_from", 1)])
    assert migrated["unique"] is True
    assert migrated["partialFilterExpression"] == {"migrated_from": {"$type": "string"}}

    messages = await _keys(db.messages)
    assert _by_key(messages, [("thread_id", 1), ("created_at", -1), ("_id", -1)])
    assert _by_key(messages, [("project_id", 1), ("created_at", 1)])
    feedback = _by_key(messages, [("project_id", 1), ("feedback.at", -1), ("_id", -1)])
    assert feedback["partialFilterExpression"] == {"feedback.rating": {"$exists": True}}

    traces = await _keys(db.query_traces)
    assert _by_key(traces, [("message_id", 1)])["unique"] is True
    assert _by_key(traces, [("project_id", 1), ("created_at", -1)])
    assert _by_key(traces, [("created_at", 1)])["expireAfterSeconds"] == 2592000

    sources = await _keys(db.sources)
    assert _by_key(sources, [("project_id", 1), ("created_at", -1)])
    assert _by_key(sources, [("project_id", 1), ("key", 1)])["unique"] is True
    assert _by_key(sources, [("sync.status", 1), ("sync.next_sync_at", 1)])

    documents = await _keys(db.documents)
    by_source = _by_key(documents, [("source_id", 1)])
    assert by_source["partialFilterExpression"] == {"source_id": {"$type": "string"}}


async def test_init_db_is_idempotent(db):
    await database.init_db(db)
    before = {
        c: set(await _keys(db[c]))
        for c in ("threads", "messages", "query_traces", "sources", "documents")
    }

    await database.init_db(db)  # a second start changes nothing and does not raise

    after = {c: set(await _keys(db[c])) for c in before}
    assert before == after


async def test_changing_trace_ttl_updates_the_index_in_place(db, monkeypatch):
    await database.init_db(db)
    monkeypatch.setattr(settings, "TRACE_TTL_DAYS", 7)

    await database.init_db(db)  # used to raise IndexOptionsConflict and stop the API starting

    ttl = _by_key(await _keys(db.query_traces), [("created_at", 1)])
    assert ttl["expireAfterSeconds"] == 7 * 86400
