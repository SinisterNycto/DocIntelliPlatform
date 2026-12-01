"""Live organization-membership check against Clerk's Backend API.

One small request per question: `GET /v1/organizations/{org}/memberships?user_id=<id>&limit=1`
answers `{"data": [...], "total_count": n}`; the user is a member iff `total_count >= 1`.
Answers (yes and no) are cached for `ttl_s` per (user, org). When Clerk can't be asked and there
is no fresh answer, `DirectoryUnavailable` is raised: a stale yes is never reused.
"""

import logging
import re
import time
from collections import OrderedDict
from collections.abc import Callable

import httpx

from app.ports import DirectoryUnavailable

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.clerk.com/v1"
_TIMEOUT_S = 5.0
# Clerk ids are `user_...` / `org_...` with alphanumerics only; anything else could change the
# request path or query, so it is refused (and is certainly not a member).
_ID = re.compile(r"[A-Za-z0-9_]{1,128}")


class ClerkDirectory:
    def __init__(
        self,
        secret_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
        ttl_s: float = 60,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = 10_000,
    ):
        self._secret_key = secret_key
        self._transport = transport
        self._ttl_s = ttl_s
        self._clock = clock
        self._max_entries = max_entries
        # (user_id, org_id) -> (answer, time it was fetched), oldest first.
        self._cache: OrderedDict[tuple[str, str], tuple[bool, float]] = OrderedDict()
        self._client: httpx.AsyncClient | None = None

    async def is_member(self, user_id: str, org_id: str) -> bool:
        if not _ID.fullmatch(user_id or "") or not _ID.fullmatch(org_id or ""):
            return False
        key = (user_id, org_id)
        cached = self._cache.get(key)
        if cached is not None and self._clock() - cached[1] < self._ttl_s:
            return cached[0]
        answer = await self._ask(user_id, org_id)
        self._store(key, answer)
        return answer

    async def aclose(self) -> None:
        """Close the HTTP client (at shutdown). A later question opens a new one."""
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    def _store(self, key: tuple[str, str], answer: bool) -> None:
        self._cache.pop(key, None)
        self._cache[key] = (answer, self._clock())
        while len(self._cache) > self._max_entries:
            self._cache.popitem(last=False)

    async def _ask(self, user_id: str, org_id: str) -> bool:
        if not self._secret_key:
            raise DirectoryUnavailable("CLERK_SECRET_KEY is not set")
        client = self._client
        if client is None:
            client = self._client = httpx.AsyncClient(
                base_url=_BASE_URL, timeout=_TIMEOUT_S, transport=self._transport
            )
        failure = None
        try:
            response = await client.get(
                f"/organizations/{org_id}/memberships",
                params={"user_id": user_id, "limit": 1},
                headers={"Authorization": f"Bearer {self._secret_key}"},
            )
        except httpx.HTTPError as exc:
            # Only the exception class is kept: messages could echo request details.
            failure = type(exc).__name__
        if failure is not None:  # raised outside `except` so no exception is chained
            logger.warning("clerk membership check failed: %s", failure)
            raise DirectoryUnavailable("clerk could not be reached")
        if response.status_code == 404:  # the organization no longer exists
            return False
        if response.status_code != 200:
            logger.warning("clerk membership check failed: HTTP %s", response.status_code)
            raise DirectoryUnavailable(f"clerk answered HTTP {response.status_code}")
        try:
            total = response.json()["total_count"]
        except (ValueError, KeyError, TypeError):
            total = None
        if isinstance(total, bool) or not isinstance(total, int):
            logger.warning("clerk membership check failed: unreadable body")
            raise DirectoryUnavailable("clerk answered with an unreadable body")
        return total >= 1
