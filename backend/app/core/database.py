from functools import cache

from pymongo import AsyncMongoClient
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
    await db.projects.create_index("name")
    await db.documents.create_index("project_id")
    await db.chat_sessions.create_index("project_id")
    await db.messages.create_index("session_id")
    await db.study_notes.create_index("project_id")
    await db.flashcards.create_index("project_id")
