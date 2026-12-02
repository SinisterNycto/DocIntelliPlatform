"""Project deletion from the API side: hide the data at once, let the worker remove it."""

import logging
from datetime import UTC, datetime

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app.tasks import enqueue

logger = logging.getLogger(__name__)


async def request_project_deletion(db: AsyncDatabase, project_id: str) -> None:
    """Mark the project and its documents `deleting` (hidden immediately) and enqueue removal."""
    now = datetime.now(UTC)
    await db.projects.update_one(
        {"_id": ObjectId(project_id)}, {"$set": {"status": "deleting", "deleting_since": now}}
    )
    await db.documents.update_many(
        {"project_id": project_id},
        {"$set": {"status": "deleting", "status_changed_at": now, "updated_at": now}},
    )
    await enqueue.enqueue_delete_project(project_id)


_TRACE_DELETE_BATCH = 500


async def _delete_conversations(db: AsyncDatabase, thread_filter: dict) -> int:
    """Delete the matching threads with their messages and query traces."""
    thread_ids = [str(t["_id"]) async for t in db.threads.find(thread_filter, {"_id": 1})]
    for thread_id in thread_ids:
        message_ids = [
            m["_id"] async for m in db.messages.find({"thread_id": thread_id}, {"_id": 1})
        ]
        for start in range(0, len(message_ids), _TRACE_DELETE_BATCH):
            batch = message_ids[start : start + _TRACE_DELETE_BATCH]
            await db.query_traces.delete_many({"message_id": {"$in": batch}})
        await db.messages.delete_many({"thread_id": thread_id})
        await db.threads.delete_one({"_id": ObjectId(thread_id)})
    return len(thread_ids)


async def request_user_deletion(db: AsyncDatabase, user_id: str | None) -> int:
    """Delete every personal project a user owns and their conversations (threads, messages,
    traces) in organization projects. Organization projects, sources and documents they added stay
    with the organization. Returns how many projects were scheduled. An id that is not a
    non-empty string deletes nothing: it would reach the database filters as an operator."""
    if not isinstance(user_id, str) or not user_id.strip():
        logger.warning("Refusing to delete a user without a valid id")
        return 0
    project_ids = [
        str(p["_id"])
        async for p in db.projects.find({"user_id": user_id, "org_id": None}, {"_id": 1})
    ]
    for project_id in project_ids:
        await request_project_deletion(db, project_id)
    org_project_ids = [
        str(p["_id"]) async for p in db.projects.find({"org_id": {"$nin": [None, ""]}}, {"_id": 1})
    ]
    threads = await _delete_conversations(
        db, {"user_id": user_id, "project_id": {"$in": org_project_ids}}
    )
    # Their personal entries go with them; what they did in an organization is that
    # organization's record and stays.
    await db.audit_log.delete_many({"user_id": user_id, "org_id": None})
    # Every token they hold, personal and organization ones.
    await db.api_tokens.delete_many({"user_id": user_id})
    logger.info(
        "Scheduled deletion of %d projects and removed %d organization threads for user %s",
        len(project_ids),
        threads,
        user_id,
    )
    return len(project_ids)


async def request_org_deletion(db: AsyncDatabase, org_id: str | None) -> int:
    """Delete every project of an organization. An empty id deletes nothing: matching
    `org_id: None` would hit every personal project. Returns how many projects were scheduled."""
    if not isinstance(org_id, str) or not org_id.strip():
        logger.warning("Refusing to delete an organization without an id")
        return 0
    project_ids = [str(p["_id"]) async for p in db.projects.find({"org_id": org_id}, {"_id": 1})]
    for project_id in project_ids:
        await request_project_deletion(db, project_id)
    await db.audit_log.delete_many({"org_id": org_id})
    await db.api_tokens.delete_many({"org_id": org_id})
    logger.info("Scheduled deletion of %d projects for organization %s", len(project_ids), org_id)
    return len(project_ids)
