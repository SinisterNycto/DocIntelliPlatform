"""MongoDB full-text search (mongot) through the LexicalIndex adapter. Needs Docker; slow-ish."""

import asyncio
import time
import uuid

import pytest
from pymongo import AsyncMongoClient
from pymongo.errors import OperationFailure

from app.adapters.mongo_search import MongoSearchIndex
from app.core import database
from app.core.config import settings

pytestmark = pytest.mark.mongot


@pytest.fixture
async def atlas_db(atlas_url, monkeypatch):
    monkeypatch.setattr(settings, "MONGOT_ENABLED", True)
    client = AsyncMongoClient(atlas_url)
    db = client[f"test_{uuid.uuid4().hex}"]
    yield db
    await client.drop_database(db.name)
    await client.close()


async def test_search_filters_by_project(atlas_db):
    await database.init_db(atlas_db)
    await database.init_db(atlas_db)  # idempotent: the index already exists the second time
    await atlas_db.chunks.insert_many(
        [
            {"_id": "a:1:0", "project_id": "A", "text": "Configure retries on the HTTP transport."},
            {"_id": "a:1:1", "project_id": "A", "text": "The vacation policy for employees."},
            {"_id": "b:1:0", "project_id": "B", "text": "The transport retries three times."},
        ]
    )
    index = MongoSearchIndex(atlas_db)

    deadline, hits = time.monotonic() + 60, []
    while not hits and time.monotonic() < deadline:
        try:
            hits = await index.search("A", "transport retries", top_k=5)
        except OperationFailure:  # the new index isn't queryable yet
            hits = []
        if not hits:
            await asyncio.sleep(0.5)

    assert [h.chunk_id for h in hits] == ["a:1:0"]
    assert hits[0].score > 0
    names = [i["name"] async for i in await atlas_db.chunks.list_search_indexes()]
    assert names == ["chunks_text"]
