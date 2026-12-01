import asyncio
import logging
from functools import cache

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import CollectionInvalid, OperationFailure
from pymongo.operations import SearchIndexModel

from app.adapters.mongo_search import SEARCH_INDEX, SEARCH_INDEX_DEFINITION
from app.core.config import settings

logger = logging.getLogger(__name__)
SEARCH_INDEX_ATTEMPTS = 30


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
    await db.projects.create_index([("org_id", ASCENDING), ("created_at", DESCENDING)])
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
    # Phase 5: threads, traces, sources.
    # At most one migrated-v1 thread per project (app/core/migrations.py); ordinary threads have
    # no `migrated_from`.
    await db.threads.create_index(
        [("project_id", ASCENDING), ("migrated_from", ASCENDING)],
        unique=True,
        partialFilterExpression={"migrated_from": {"$type": "string"}},
    )
    await db.threads.create_index(
        [
            ("project_id", ASCENDING),
            ("user_id", ASCENDING),
            ("updated_at", DESCENDING),
            ("_id", DESCENDING),
        ]
    )
    await db.messages.create_index(
        [("thread_id", ASCENDING), ("created_at", DESCENDING), ("_id", DESCENDING)]
    )
    await db.messages.create_index(
        [("project_id", ASCENDING), ("feedback.at", DESCENDING), ("_id", DESCENDING)],
        partialFilterExpression={"feedback.rating": {"$exists": True}},
    )
    await db.query_traces.create_index([("message_id", ASCENDING)], unique=True)
    await db.query_traces.create_index([("project_id", ASCENDING), ("created_at", DESCENDING)])
    # A TTL index must be single-field, hence a second index on created_at alone.
    await _ensure_trace_ttl(db)
    await db.sources.create_index([("project_id", ASCENDING), ("created_at", DESCENDING)])
    await db.sources.create_index([("project_id", ASCENDING), ("key", ASCENDING)], unique=True)
    await db.sources.create_index([("sync.status", ASCENDING), ("sync.next_sync_at", ASCENDING)])
    await db.documents.create_index(
        [("source_id", ASCENDING)], partialFilterExpression={"source_id": {"$type": "string"}}
    )
    # Audit log: an organization's entries (admins) and a member's own, newest first.
    await db.audit_log.create_index(
        [("org_id", ASCENDING), ("user_id", ASCENDING), ("at", DESCENDING), ("_id", DESCENDING)]
    )
    await db.audit_log.create_index(
        [("org_id", ASCENDING), ("at", DESCENDING), ("_id", DESCENDING)]
    )
    # Access tokens: looked up by prefix on every use; listed per user and workspace.
    await db.api_tokens.create_index([("prefix", ASCENDING)], unique=True)
    await db.api_tokens.create_index([("user_id", ASCENDING), ("org_id", ASCENDING)])
    await db.api_tokens.create_index([("org_id", ASCENDING)])
    if settings.MONGOT_ENABLED:
        await _ensure_search_index(db)


async def _ensure_trace_ttl(db: AsyncDatabase) -> None:
    """Create the trace TTL index, or change its lifetime in place when TRACE_TTL_DAYS changed
    (create_index would fail with an options conflict and stop the API starting)."""
    seconds = settings.TRACE_TTL_DAYS * 86400
    try:
        await db.query_traces.create_index([("created_at", ASCENDING)], expireAfterSeconds=seconds)
    except OperationFailure as exc:
        if exc.code not in (85, 86):  # IndexOptionsConflict, IndexKeySpecsConflict
            raise
        await db.command(
            "collMod",
            "query_traces",
            index={"keyPattern": {"created_at": 1}, "expireAfterSeconds": seconds},
        )


async def _ensure_search_index(db: AsyncDatabase) -> None:
    """Create the chunks full-text index once. mongot can lag mongod at startup, so retry;
    lexical search isn't on the query path yet, so failing here only logs."""
    try:
        await db.create_collection("chunks")
    except CollectionInvalid:
        pass  # already exists
    for attempt in range(SEARCH_INDEX_ATTEMPTS):
        try:
            names = [i["name"] async for i in await db.chunks.list_search_indexes()]
            if SEARCH_INDEX not in names:
                await db.chunks.create_search_index(
                    SearchIndexModel(name=SEARCH_INDEX, definition=SEARCH_INDEX_DEFINITION)
                )
            return
        except OperationFailure as exc:
            if attempt == SEARCH_INDEX_ATTEMPTS - 1:
                logger.error("could not create the search index %s: %s", SEARCH_INDEX, exc)
                return
            await asyncio.sleep(2)
