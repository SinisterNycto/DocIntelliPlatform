from functools import cache

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import settings


@cache
def get_client() -> AsyncMongoClient:
    """One client per process, created on first use (not at import time)."""
    return AsyncMongoClient(settings.MONGODB_URI)


def get_db() -> AsyncDatabase:
    """FastAPI dependency returning the application database."""
    return get_client()[settings.DATABASE_NAME]


async def init_db(db: AsyncDatabase) -> None:
    """Create the indexes the API's queries rely on. Safe to run on every startup."""
    await db.projects.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    await db.documents.create_index([("project_id", ASCENDING)])
    await db.documents.create_index([("project_id", ASCENDING), ("status", ASCENDING)])
    await db.documents.create_index([("status", ASCENDING), ("status_changed_at", ASCENDING)])
    # One row per source URI in a project; re-ingesting bumps its version. Partial so v1 rows
    # (no `uri`) don't collide.
    await db.documents.create_index(
        [("project_id", ASCENDING), ("uri", ASCENDING)],
        unique=True,
        partialFilterExpression={"uri": {"$type": "string"}},
    )
    await db.chunks.create_index([("document_id", ASCENDING), ("version", ASCENDING)])
    await db.chunks.create_index([("project_id", ASCENDING)])
    await db.messages.create_index([("project_id", ASCENDING), ("created_at", ASCENDING)])
