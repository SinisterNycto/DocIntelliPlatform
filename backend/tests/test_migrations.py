from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId

from app.core.migrations import migrate_v1_messages

T0 = datetime(2026, 1, 1, tzinfo=UTC)


async def _project(db, user_id):
    return str((await db.projects.insert_one({"name": "p", "user_id": user_id})).inserted_id)


async def _v1_messages(db, project_id, count, start=T0):
    for i in range(count):
        await db.messages.insert_one(
            {
                "project_id": project_id,
                "role": "user" if i % 2 == 0 else "assistant",
                "content": f"m{i}",
                "created_at": start + timedelta(minutes=i),
            }
        )


async def test_migrate_v1_messages_groups_by_project(db):
    p1, p2 = await _project(db, "alice"), await _project(db, "bob")
    await _v1_messages(db, p1, 3)
    await _v1_messages(db, p2, 2, start=T0 + timedelta(days=1))

    assert await migrate_v1_messages(db) == 2

    threads = {t["project_id"]: t async for t in db.threads.find()}
    assert set(threads) == {p1, p2}
    assert threads[p1]["user_id"] == "alice"
    assert threads[p2]["user_id"] == "bob"
    for t in threads.values():
        assert t["title"] == "Earlier chat"
        assert t["title_set"] is True
    # Mongo returns naive datetimes (UTC)
    assert threads[p1]["created_at"].replace(tzinfo=UTC) == T0
    assert threads[p1]["updated_at"].replace(tzinfo=UTC) == T0 + timedelta(minutes=2)
    async for m in db.messages.find():
        assert m["thread_id"] == str(threads[m["project_id"]]["_id"])
        assert m["user_id"] == threads[m["project_id"]]["user_id"]
        assert m["status"] == "complete"

    assert await migrate_v1_messages(db) == 0  # idempotent
    assert await db.threads.count_documents({}) == 2


async def test_migrate_leaves_threaded_messages_alone(db):
    p1 = await _project(db, "alice")
    await db.messages.insert_one(
        {"project_id": p1, "thread_id": "t1", "user_id": "alice", "role": "user", "content": "x"}
    )

    assert await migrate_v1_messages(db) == 0
    assert await db.threads.count_documents({}) == 0


async def test_migrate_drops_messages_of_missing_projects(db):
    alive = await _project(db, "alice")
    gone = str(ObjectId())
    await _v1_messages(db, alive, 1)
    await _v1_messages(db, gone, 2)
    await _v1_messages(db, "not-an-object-id", 1)

    assert await migrate_v1_messages(db) == 1

    assert await db.messages.count_documents({"project_id": gone}) == 0
    assert await db.messages.count_documents({"project_id": "not-an-object-id"}) == 0
    assert await db.messages.count_documents({"project_id": alive}) == 1
    assert await db.threads.count_documents({}) == 1


async def test_migrate_reuses_the_thread_after_an_interrupted_run(db):
    p1 = await _project(db, "alice")
    await _v1_messages(db, p1, 2)
    assert await migrate_v1_messages(db) == 1
    # Simulate a crash after the thread was inserted but before the messages were updated.
    await db.messages.update_many({}, {"$unset": {"thread_id": ""}})

    assert await migrate_v1_messages(db) == 0

    assert await db.threads.count_documents({}) == 1
    thread = await db.threads.find_one()
    assert await db.messages.count_documents({"thread_id": str(thread["_id"])}) == 2


async def test_migration_thread_is_unique_per_project(db):
    from pymongo.errors import DuplicateKeyError

    doc = {"project_id": "p", "migrated_from": "v1_messages"}
    await db.threads.insert_one(dict(doc))
    with pytest.raises(DuplicateKeyError):
        await db.threads.insert_one(dict(doc))
    await db.threads.insert_many([{"project_id": "p"}, {"project_id": "p"}])  # ordinary threads
