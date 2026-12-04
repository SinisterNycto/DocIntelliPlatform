"""Hosted mode: daily question caps for the public demo.

Each user may ask HOSTED_QUESTIONS_PER_USER_PER_DAY questions per UTC day, and everyone together
HOSTED_QUESTIONS_PER_DAY. The user's counter is checked first, so a user over their own cap never
uses up the overall count. Counters expire an hour after the UTC day ends. Like the per-minute
limiter, a Redis outage lets questions through (logged). Off unless HOSTED_MODE is set.
"""

import logging
import math
from datetime import UTC, datetime, time, timedelta

from fastapi import Depends, HTTPException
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
