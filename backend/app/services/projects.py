import asyncio
import logging

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app.vectorstore import pinecone_store

logger = logging.getLogger(__name__)


async def delete_project_data(db: AsyncDatabase, project_id: str) -> None:
    """Delete a project and everything that belongs to it, vectors included."""
    await db.messages.delete_many({"project_id": project_id})
    await db.documents.delete_many({"project_id": project_id})
    await db.projects.delete_one({"_id": ObjectId(project_id)})
    await asyncio.to_thread(
        pinecone_store.get_vector_store_manager().delete_namespace, project_id
    )


async def delete_user_data(db: AsyncDatabase, user_id: str) -> int:
    """Delete every project owned by a user. Returns how many projects were removed."""
    project_ids = [str(p["_id"]) async for p in db.projects.find({"user_id": user_id}, {"_id": 1})]
    for project_id in project_ids:
        await delete_project_data(db, project_id)
    logger.info("Deleted %d projects for user %s", len(project_ids), user_id)
    return len(project_ids)
