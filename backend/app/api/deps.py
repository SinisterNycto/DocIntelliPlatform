"""Authorization helpers shared by every project-scoped route."""

from bson import ObjectId
from fastapi import Depends, HTTPException
from pymongo.asynchronous.database import AsyncDatabase

from app.api.auth import get_current_user
from app.container import Services
from app.core.database import get_db
from app.core.ratelimit import rate_limit

PROJECT_NOT_FOUND = "project not found"
THREAD_NOT_FOUND = "thread not found"
MESSAGE_NOT_FOUND = "message not found"
SOURCE_NOT_FOUND = "source not found"

# Uploads and source creation share one budget per user.
ingest_limit = Depends(rate_limit("ingest", limit=10, window_s=60))


async def load_owned_project(db: AsyncDatabase, project_id: str, user_id: str) -> dict:
    """Return the project if `user_id` owns it.

    Missing, malformed, foreign and being-deleted IDs all get the same 404, so callers can't
    probe which project IDs exist.
    """
    if not ObjectId.is_valid(project_id):
        raise HTTPException(status_code=404, detail=PROJECT_NOT_FOUND)
    project = await db.projects.find_one(
        {"_id": ObjectId(project_id), "user_id": user_id, "status": {"$ne": "deleting"}}
    )
    if project is None:
        raise HTTPException(status_code=404, detail=PROJECT_NOT_FOUND)
    return project


async def get_owned_project(
    project_id: str,
    user_id: str = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> dict:
    return await load_owned_project(db, project_id, user_id)


def ensure_index_matches(project: dict, services: Services) -> None:
    """409 when the project's vectors were made by another embedder than the one searching them.

    Its vectors live in a different index, so a search would find nothing and look like an empty
    project. Projects without an `embedder_id` (created before v2) are not guarded.
    """
    indexed_with = project.get("embedder_id")
    if indexed_with and indexed_with != services.embedder.id:
        raise HTTPException(
            status_code=409,
            detail=(
                f"this project was indexed with {indexed_with}; create a new project "
                f"to use {services.embedder.id}"
            ),
        )


async def load_owned_thread(db: AsyncDatabase, thread_id: str, user_id: str) -> dict:
    """Return the thread if `user_id` owns it and still owns its (not being deleted) project.

    Missing, malformed, foreign and orphaned threads all get the same 404.
    """
    if not ObjectId.is_valid(thread_id):
        raise HTTPException(status_code=404, detail=THREAD_NOT_FOUND)
    thread = await db.threads.find_one({"_id": ObjectId(thread_id), "user_id": user_id})
    if thread is None:
        raise HTTPException(status_code=404, detail=THREAD_NOT_FOUND)
    try:
        await load_owned_project(db, thread["project_id"], user_id)
    except HTTPException as exc:
        raise HTTPException(status_code=404, detail=THREAD_NOT_FOUND) from exc
    return thread


async def get_owned_thread(
    thread_id: str,
    user_id: str = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> dict:
    return await load_owned_thread(db, thread_id, user_id)


async def load_owned_message(db: AsyncDatabase, message_id: str, user_id: str) -> dict:
    """Return the message if `user_id` wrote it (or it answers them) and still owns its thread.

    Missing, malformed, foreign and orphaned messages all get the same 404.
    """
    if not ObjectId.is_valid(message_id):
        raise HTTPException(status_code=404, detail=MESSAGE_NOT_FOUND)
    message = await db.messages.find_one({"_id": ObjectId(message_id), "user_id": user_id})
    if message is None:
        raise HTTPException(status_code=404, detail=MESSAGE_NOT_FOUND)
    try:
        await load_owned_thread(db, message["thread_id"], user_id)
    except HTTPException as exc:
        raise HTTPException(status_code=404, detail=MESSAGE_NOT_FOUND) from exc
    return message


async def get_owned_message(
    message_id: str,
    user_id: str = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> dict:
    return await load_owned_message(db, message_id, user_id)


async def load_owned_source(db: AsyncDatabase, source_id: str, user_id: str) -> dict:
    """Return the source if `user_id` owns it and still owns its (not being deleted) project.

    Missing, malformed, foreign and orphaned sources all get the same 404.
    """
    if not ObjectId.is_valid(source_id):
        raise HTTPException(status_code=404, detail=SOURCE_NOT_FOUND)
    source = await db.sources.find_one({"_id": ObjectId(source_id), "user_id": user_id})
    if source is None:
        raise HTTPException(status_code=404, detail=SOURCE_NOT_FOUND)
    try:
        await load_owned_project(db, source["project_id"], user_id)
    except HTTPException as exc:
        raise HTTPException(status_code=404, detail=SOURCE_NOT_FOUND) from exc
    return source


async def get_owned_source(
    source_id: str,
    user_id: str = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> dict:
    return await load_owned_source(db, source_id, user_id)
