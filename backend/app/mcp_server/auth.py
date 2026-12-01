"""Bearer-token gate in front of the MCP endpoint, as a pure ASGI wrapper.

Order: token -> organization membership (organization tokens) -> rate limit -> identity. Nothing
reaches the SDK until all pass. Every rejected credential (missing, malformed, unknown, expired,
revoked, or a token whose owner left the organization) gets the same 401. When Clerk can't say
whether the owner is still a member the answer is 503 with no data: never fail open.
"""

import logging
from collections.abc import Callable

from fastapi import HTTPException
from pymongo.asynchronous.database import AsyncDatabase
from redis.asyncio import Redis
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.container import Services
from app.core.ratelimit import check_rate
from app.core.workspace import Principal
from app.ports import DirectoryUnavailable
from app.services.tokens import verify_token

logger = logging.getLogger(__name__)

PRINCIPAL_KEY = "docintelli.principal"
RATE_BUCKET = "mcp"
RATE_LIMIT = 60
RATE_WINDOW_S = 60


def _unauthorized() -> JSONResponse:
    return JSONResponse(
        {"error": "unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"}
    )


def _bearer(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            scheme, _, token = value.decode("latin-1").partition(" ")
            if scheme.lower() == "bearer" and token.strip():
                return token.strip()
            return None
    return None


class TokenAuth:
    """Wraps `inner` (the SDK's ASGI app). The three callables return the database, the services
    and Redis at request time, so tests can substitute them like they do for the REST routes."""

    def __init__(
        self,
        inner: ASGIApp,
        get_db: Callable[[], AsyncDatabase],
        get_services: Callable[[], Services],
        get_redis: Callable[[], Redis],
    ):
        self.inner = inner
        self._db = get_db
        self._services = get_services
        self._redis = get_redis

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.inner(scope, receive, send)
            return
        rejected = await self._check(scope)
        if rejected is not None:
            await rejected(scope, receive, send)
            return
        await self.inner(scope, receive, send)

    async def _check(self, scope: Scope) -> JSONResponse | None:
        presented = _bearer(scope)
        if presented is None:
            return _unauthorized()
        identity = await verify_token(self._db(), presented)
        if identity is None:
            return _unauthorized()
        if identity.org_id is not None:
            directory = self._services().directory
            try:
                if directory is None:
                    raise DirectoryUnavailable("no membership directory")
                member = await directory.is_member(identity.user_id, identity.org_id)
            except DirectoryUnavailable:
                return JSONResponse({"error": "service unavailable"}, status_code=503)
            if not member:
                return _unauthorized()
        try:
            await check_rate(
                self._redis(), RATE_BUCKET, identity.user_id, RATE_LIMIT, RATE_WINDOW_S
            )
        except HTTPException as exc:
            return JSONResponse(
                {"error": "rate limit exceeded"}, status_code=exc.status_code, headers=exc.headers
            )
        # A member: tools can look things up but never manage anything.
        scope[PRINCIPAL_KEY] = Principal(identity.user_id, identity.org_id, "member")
        return None
