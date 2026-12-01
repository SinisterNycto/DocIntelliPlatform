"""Authorization helpers shared by every project-scoped route."""

from bson import ObjectId
from fastapi import Depends, HTTPException
from pymongo.asynchronous.database import AsyncDatabase

from app.api.auth import get_principal
from app.container import Services
from app.core.database import get_db
from app.core.ratelimit import rate_limit
from app.core.workspace import Principal

PROJECT_NOT_FOUND = "project not found"
THREAD_NOT_FOUND = "thread not found"
MESSAGE_NOT_FOUND = "message not found"
SOURCE_NOT_FOUND = "source not found"

# Uploads and source creation share one budget per user.
ingest_limit = Depends(rate_limit("ingest", limit=10, window_s=60))


async def load_project(db: AsyncDatabase, project_id: str, who: Principal) -> dict:
    """Return the project if it belongs to the caller's active workspace.

    Missing, malformed, foreign (another person's, another organization's, or one the caller
    created in an organization they are no longer working in) and being-deleted IDs all get the
    same 404, so callers can't probe which project IDs exist.
    """
    if not ObjectId.is_valid(project_id):
        raise HTTPException(status_code=404, detail=PROJECT_NOT_FOUND)
    project = await db.projects.find_one(
        {"_id": ObjectId(project_id), "status": {"$ne": "deleting"}, **who.project_filter()}
    )
    if project is None:
        raise HTTPException(status_code=404, detail=PROJECT_NOT_FOUND)
    return project


def require_manage(who: Principal) -> None:
    """403 for an organization member. Call it after the project is loaded, so a foreign project
    is still a 404 and only someone who can already see it learns that it needs an admin."""
    if not who.can_manage:
        raise HTTPException(status_code=403, detail="admins only")


async def get_workspace_project(
    project_id: str,
    who: Principal = Depends(get_principal),
    db: AsyncDatabase = Depends(get_db),
) -> dict:
    return await load_project(db, project_id, who)


async def get_managed_project(
    project_id: str,
    who: Principal = Depends(get_principal),
    db: AsyncDatabase = Depends(get_db),
) -> dict:
    project = await load_project(db, project_id, who)
    require_manage(who)
    return project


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


async def load_owned_thread(db: AsyncDatabase, thread_id: str, who: Principal) -> dict:
    """Return the thread if the caller wrote it and its (not being deleted) project is in their
    workspace.

    Missing, malformed, foreign and orphaned threads all get the same 404.
    """
    if not ObjectId.is_valid(thread_id):
        raise HTTPException(status_code=404, detail=THREAD_NOT_FOUND)
    thread = await db.threads.find_one({"_id": ObjectId(thread_id), "user_id": who.user_id})
    if thread is None:
        raise HTTPException(status_code=404, detail=THREAD_NOT_FOUND)
    try:
        await load_project(db, thread["project_id"], who)
    except HTTPException as exc:
        raise HTTPException(status_code=404, detail=THREAD_NOT_FOUND) from exc
    return thread


async def get_owned_thread(
    thread_id: str,
    who: Principal = Depends(get_principal),
    db: AsyncDatabase = Depends(get_db),
) -> dict:
    return await load_owned_thread(db, thread_id, who)


async def load_owned_message(db: AsyncDatabase, message_id: str, who: Principal) -> dict:
    """Return the message if the caller wrote it (or it answers them) and still owns its thread.

    Missing, malformed, foreign and orphaned messages all get the same 404.
    """
    if not ObjectId.is_valid(message_id):
        raise HTTPException(status_code=404, detail=MESSAGE_NOT_FOUND)
    message = await db.messages.find_one({"_id": ObjectId(message_id), "user_id": who.user_id})
    if message is None:
        raise HTTPException(status_code=404, detail=MESSAGE_NOT_FOUND)
    try:
        await load_owned_thread(db, message["thread_id"], who)
    except HTTPException as exc:
        raise HTTPException(status_code=404, detail=MESSAGE_NOT_FOUND) from exc
    return message


async def get_owned_message(
    message_id: str,
    who: Principal = Depends(get_principal),
    db: AsyncDatabase = Depends(get_db),
) -> dict:
    return await load_owned_message(db, message_id, who)


async def load_owned_source(db: AsyncDatabase, source_id: str, who: Principal) -> dict:
    """Return the source if its (not being deleted) project is in the caller's workspace. Sources
    belong to their project, not to whoever added them.

    Missing, malformed, foreign and orphaned sources all get the same 404.
    """
    if not ObjectId.is_valid(source_id):
        raise HTTPException(status_code=404, detail=SOURCE_NOT_FOUND)
    source = await db.sources.find_one({"_id": ObjectId(source_id)})
    if source is None:
        raise HTTPException(status_code=404, detail=SOURCE_NOT_FOUND)
    try:
        await load_project(db, source["project_id"], who)
    except HTTPException as exc:
        raise HTTPException(status_code=404, detail=SOURCE_NOT_FOUND) from exc
    return source


async def get_owned_source(
    source_id: str,
    who: Principal = Depends(get_principal),
    db: AsyncDatabase = Depends(get_db),
) -> dict:
    return await load_owned_source(db, source_id, who)


async def get_managed_source(
    source_id: str,
    who: Principal = Depends(get_principal),
    db: AsyncDatabase = Depends(get_db),
) -> dict:
    source = await load_owned_source(db, source_id, who)
    require_manage(who)
    return source
