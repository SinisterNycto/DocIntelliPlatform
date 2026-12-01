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


async def request_user_deletion(db: AsyncDatabase, user_id: str) -> int:
    """Delete every personal project a user owns (organization projects they created stay with
    the organization). Returns how many projects were scheduled."""
    project_ids = [
        str(p["_id"])
        async for p in db.projects.find({"user_id": user_id, "org_id": None}, {"_id": 1})
    ]
    for project_id in project_ids:
        await request_project_deletion(db, project_id)
    logger.info("Scheduled deletion of %d projects for user %s", len(project_ids), user_id)
    return len(project_ids)
