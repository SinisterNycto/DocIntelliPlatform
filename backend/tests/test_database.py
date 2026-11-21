import uuid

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
    assert "study_notes" not in await db.list_collection_names()
