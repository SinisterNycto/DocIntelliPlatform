"""Hosted mode: daily question caps and per-person project and document limits for the public demo.

Each user may ask HOSTED_QUESTIONS_PER_USER_PER_DAY questions per UTC day, and everyone together
HOSTED_QUESTIONS_PER_DAY. The user's counter is checked first, so a user over their own cap never
uses up the overall count. Counters expire an hour after the UTC day ends. Like the per-minute
limiter, a Redis outage lets questions through (logged).

A person may also create HOSTED_MAX_PROJECTS_PER_USER projects and hold
HOSTED_MAX_DOCUMENTS_PER_USER documents, counted over the projects they created in every workspace.
Uploads and new sources are checked by the API; source syncs stop adding new documents once the
project creator's allowance is used. All of it is off unless HOSTED_MODE is set.
"""

import logging
import math
from datetime import UTC, datetime, time, timedelta

from fastapi import Depends, HTTPException
from pymongo.database import Database
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.api.auth import get_current_user
from app.core.config import settings
from app.core.ratelimit import get_redis

logger = logging.getLogger(__name__)

HOSTED_LIMIT_MESSAGE = (
    "Today's question limit for the hosted demo is reached. "
    "Try again tomorrow, or run DocIntelli yourself."
)


async def _incr_until(redis: Redis, key: str, expire_at: datetime) -> int:
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expireat(key, expire_at)
        count, _ = await pipe.execute()
    return count


async def count_question(redis: Redis, user_id: str, now: datetime) -> None:
    """Count one question for `user_id` on `now`'s UTC day; 429 once a daily cap is passed."""
    now = now.astimezone(UTC)
    day = now.date()
    midnight = datetime.combine(day + timedelta(days=1), time(), tzinfo=UTC)
    expire_at = midnight + timedelta(hours=1)
    prefix = f"hosted:q:{day.isoformat()}"
    try:
        over = (
            await _incr_until(redis, f"{prefix}:u:{user_id}", expire_at)
            > settings.HOSTED_QUESTIONS_PER_USER_PER_DAY
            or await _incr_until(redis, f"{prefix}:all", expire_at)
            > settings.HOSTED_QUESTIONS_PER_DAY
        )
    except RedisError as exc:
        logger.warning("hosted question cap unavailable, allowing request: %s", exc)
        return
    if over:
        retry_after = max(1, math.ceil((midnight - now).total_seconds()))
        raise HTTPException(
            status_code=429,
            detail=HOSTED_LIMIT_MESSAGE,
            headers={"Retry-After": str(retry_after)},
        )


async def hosted_question_cap(
    user_id: str = Depends(get_current_user), redis: Redis = Depends(get_redis)
) -> None:
    """Dependency counting a question against the daily caps; does nothing unless HOSTED_MODE."""
    if settings.HOSTED_MODE:
        await count_question(redis, user_id, datetime.now(UTC))


def _own_projects(user_id: str) -> dict:
    """The projects a person created, in any workspace, that aren't being deleted."""
    return {"user_id": user_id, "status": {"$ne": "deleting"}}


def _live_documents(project_ids: list[str]) -> dict:
    return {"project_id": {"$in": project_ids}, "status": {"$ne": "deleting"}}


def _left(used: int) -> int:
    return max(0, settings.HOSTED_MAX_DOCUMENTS_PER_USER - used)


async def _own_project_ids(db, user_id: str) -> list[str]:
    return [str(row["_id"]) async for row in db.projects.find(_own_projects(user_id), {"_id": 1})]


async def check_project_allowance(db, user_id: str) -> None:
    """403 once the user has created HOSTED_MAX_PROJECTS_PER_USER projects, in any workspace."""
    limit = settings.HOSTED_MAX_PROJECTS_PER_USER
    if len(await _own_project_ids(db, user_id)) >= limit:
        raise HTTPException(
            status_code=403, detail=f"the hosted demo allows {limit} projects per person"
        )


async def documents_left(db, user_id: str) -> int:
    """How many more documents the user may add: HOSTED_MAX_DOCUMENTS_PER_USER minus the documents
    in the projects they created (any workspace), not counting anything being deleted."""
    project_ids = await _own_project_ids(db, user_id)
    return _left(await db.documents.count_documents(_live_documents(project_ids)))


def documents_left_sync(db: Database, user_id: str) -> int:
    """`documents_left` for the sync driver (the source sync worker)."""
    project_ids = [str(row["_id"]) for row in db.projects.find(_own_projects(user_id), {"_id": 1})]
    return _left(db.documents.count_documents(_live_documents(project_ids)))


async def require_documents_left(db, user_id: str) -> int:
    """The documents left for the user; 400 when there are none."""
    left = await documents_left(db, user_id)
    if left == 0:
        limit = settings.HOSTED_MAX_DOCUMENTS_PER_USER
        raise HTTPException(
            status_code=400, detail=f"the hosted demo allows {limit} documents per person"
        )
    return left
