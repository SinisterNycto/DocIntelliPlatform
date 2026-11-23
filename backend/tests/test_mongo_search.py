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
    assert names == ["chunks_text_v2"]


async def _wait_for_hits(index, project, query, expected, timeout_s=60):
    deadline, hits = time.monotonic() + timeout_s, []
    while time.monotonic() < deadline:
        try:
            hits = [h.chunk_id for h in await index.search(project, query, top_k=5)]
        except OperationFailure:  # the new index isn't queryable yet
            hits = []
        if hits == expected:
            break
        await asyncio.sleep(0.5)
    return hits


async def test_search_finds_the_parts_of_identifiers(atlas_db):
    await database.init_db(atlas_db)
    await atlas_db.chunks.insert_many(
        [
            {
                "_id": "c:1:0",
                "project_id": "A",
                "text": "Set max_keepalive_connections to cap idle sockets.",
            },
            {
                "_id": "c:1:1",
                "project_id": "A",
                "text": "Pass httpx.Limits when you build the client.",
            },
            {
                "_id": "c:1:2",
                "project_id": "A",
                "text": "A PoolTimeout is raised when no connection is free.",
            },
            {"_id": "c:1:3", "project_id": "A", "text": "Vacation policy for employees."},
        ]
    )
    index = MongoSearchIndex(atlas_db)

    assert await _wait_for_hits(index, "A", "max_keepalive_connections", ["c:1:0"])  # whole
    assert await _wait_for_hits(index, "A", "keepalive", ["c:1:0"])  # snake_case part
    assert await _wait_for_hits(index, "A", "limits", ["c:1:1"])  # dotted name part
    assert await _wait_for_hits(index, "A", "timeout", ["c:1:2"])  # camelCase part
