"""Data migrations that run at API start. Each one is idempotent."""

import logging
from datetime import UTC, datetime

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.asynchronous.database import AsyncDatabase

logger = logging.getLogger(__name__)

V1_THREAD_TITLE = "Earlier chat"
V1_MARKER = "v1_messages"


async def migrate_v1_messages(db: AsyncDatabase) -> int:
    """Move v1 messages (one flat history per project, no `thread_id`) into one thread each.

    Each project with such messages gets a thread titled "Earlier chat" owned by the project's
    owner; its messages get that `thread_id`, the owner's `user_id` and `status: "complete"`.
    Messages of a project that no longer exists are deleted. Returns the number of threads
    created. A crash between creating a thread and updating its messages is repaired by the next
    run, which finds the thread by its `migrated_from` marker instead of creating a second one.
    """
    groups = await db.messages.aggregate(
        [
            {"$match": {"thread_id": {"$exists": False}}},
            {
                "$group": {
                    "_id": "$project_id",
                    "first": {"$min": "$created_at"},
                    "last": {"$max": "$created_at"},
                }
            },
        ],
        allowDiskUse=True,
    )
    created = 0
    async for group in groups:
        project_id = group["_id"]
        project = await _find_project(db, project_id)
        if project is None:
            result = await db.messages.delete_many(
                {"project_id": project_id, "thread_id": {"$exists": False}}
            )
            logger.info("dropped %d v1 messages of a missing project", result.deleted_count)
            continue
        user_id = project["user_id"]
        thread = await db.threads.find_one(
            {"project_id": project_id, "migrated_from": V1_MARKER}, {"_id": 1}
        )
        if thread is None:
            now = datetime.now(UTC)
            thread = {
                "project_id": project_id,
                "user_id": user_id,
                "title": V1_THREAD_TITLE,
                "title_set": True,
                "migrated_from": V1_MARKER,
                "created_at": group["first"] or now,
                "updated_at": group["last"] or now,
            }
            thread["_id"] = (await db.threads.insert_one(thread)).inserted_id
            created += 1
        await db.messages.update_many(
            {"project_id": project_id, "thread_id": {"$exists": False}},
            {"$set": {"thread_id": str(thread["_id"]), "user_id": user_id, "status": "complete"}},
        )
    return created


async def _find_project(db: AsyncDatabase, project_id) -> dict | None:
    try:
        oid = ObjectId(project_id)
    except (InvalidId, TypeError):
        return None
    return await db.projects.find_one({"_id": oid}, {"user_id": 1})
