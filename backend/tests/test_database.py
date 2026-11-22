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
