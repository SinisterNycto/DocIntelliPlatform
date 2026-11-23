"""Authorization helpers shared by every project-scoped route."""

from bson import ObjectId
from fastapi import Depends, HTTPException
from pymongo.asynchronous.database import AsyncDatabase

from app.api.auth import get_current_user
from app.container import Services
from app.core.database import get_db

PROJECT_NOT_FOUND = "project not found"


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
                f"this project was indexed with {indexed_with}; re-ingest its documents "
                f"to search with {services.embedder.id}"
            ),
        )
