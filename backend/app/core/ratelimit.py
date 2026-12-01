"""Per-user rate limiting backed by Redis.

Each (bucket, user) gets a window that starts at their first request: INCR plus
EXPIRE NX in one transaction, so a counter can never be left without an expiry.
If Redis is down we let requests through (logged): an outage of the limiter
shouldn't take the API down with it.
"""

import logging
from collections.abc import Awaitable, Callable
from functools import cache

from fastapi import Depends, HTTPException
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.api.auth import get_current_user
from app.core.config import settings

logger = logging.getLogger(__name__)


@cache
def get_redis() -> Redis:
    return Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1)


async def check_rate(redis: Redis, bucket: str, user_id: str, limit: int, window_s: int) -> None:
    """Count one request for `user_id` in `bucket`; 429 once they are over `limit` per window."""
    key = f"rl:{bucket}:{user_id}"
    try:
        async with redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, window_s, nx=True)
            pipe.ttl(key)
            count, _, ttl = await pipe.execute()
    except RedisError as exc:
        logger.warning("rate limiter unavailable, allowing request: %s", exc)
        return
    if count > limit:
        retry_after = ttl if isinstance(ttl, int) and ttl > 0 else window_s
        raise HTTPException(
            status_code=429,
            detail="rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )


def rate_limit(bucket: str, limit: int, window_s: int) -> Callable[..., Awaitable[None]]:
    """Dependency allowing `limit` requests per user per `window_s` seconds."""

    async def dependency(
        user_id: str = Depends(get_current_user), redis: Redis = Depends(get_redis)
    ) -> None:
        await check_rate(redis, bucket, user_id, limit, window_s)

    return dependency
