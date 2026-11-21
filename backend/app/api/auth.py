"""Clerk session-token verification.

Tokens are accepted only if they are RS256-signed by a key in Clerk's JWKS, issued by
our Clerk instance, unexpired, and minted for one of our own origins (`azp`).
Clients always get the same generic 401; the real reason is logged server-side.
"""

import asyncio
import hmac
import json
import logging
import time
from collections.abc import Awaitable, Callable
from functools import cache

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from fastapi import Depends, HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.algorithms import RSAAlgorithm

from app.core.config import settings

logger = logging.getLogger(__name__)

INVALID_TOKEN = "invalid or expired token"  # noqa: S105 - an error message, not a secret
PROVIDER_UNAVAILABLE = "auth provider unavailable"

bearer_scheme = HTTPBearer(auto_error=False)


class KeyNotFound(Exception):
    """The token's `kid` is not in the JWKS, even after an allowed refetch."""


class JWKSUnavailable(Exception):
    """The JWKS endpoint could not be fetched."""


class JWKSCache:
    """Caches Clerk's signing keys.

    Keys are refreshed when `ttl_s` expires. An unknown `kid` (key rotation) triggers a
    refetch, but at most once per `min_refetch_s`, so forged `kid`s can't hammer Clerk.
    """

    def __init__(
        self,
        fetch: Callable[[], Awaitable[dict]],
        ttl_s: int = 3600,
        min_refetch_s: int = 60,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._fetch = fetch
        self._ttl_s = ttl_s
        self._min_refetch_s = min_refetch_s
        self._clock = clock
        self._keys: dict[str, RSAPublicKey] = {}
        self._fetched_at: float | None = None
        self._last_miss_refetch: float | None = None
        self._lock = asyncio.Lock()

    async def get_key(self, kid: str) -> RSAPublicKey:
        async with self._lock:
            now = self._clock()
            if self._fetched_at is None or now - self._fetched_at >= self._ttl_s:
                await self._refresh()
            elif kid not in self._keys and (
                self._last_miss_refetch is None
                or now - self._last_miss_refetch >= self._min_refetch_s
            ):
                self._last_miss_refetch = now
                await self._refresh()

            key = self._keys.get(kid)
            if key is None:
                raise KeyNotFound(kid)
            return key

    async def _refresh(self) -> None:
        try:
            jwks = await self._fetch()
        except Exception as exc:
            raise JWKSUnavailable(str(exc)) from exc
        self._keys = {
            jwk["kid"]: RSAAlgorithm.from_jwk(json.dumps(jwk))
            for jwk in jwks.get("keys", [])
            if jwk.get("kty") == "RSA" and jwk.get("kid")
        }
        self._fetched_at = self._clock()


async def _fetch_clerk_jwks() -> dict:
    url = f"{settings.CLERK_ISSUER_URL.rstrip('/')}/.well-known/jwks.json"
    async with httpx.AsyncClient(timeout=5.0) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.json()


@cache
def get_jwks_cache() -> JWKSCache:
    return JWKSCache(fetch=_fetch_clerk_jwks)


_eval_token_logged = False


def _eval_user(token: str) -> str | None:
    """The eval user, if `token` is the dev-only eval token (never in production)."""
    global _eval_token_logged
    expected = settings.EVAL_AUTH_TOKEN
    if settings.ENV != "development" or not expected:
        return None
    if not hmac.compare_digest(token.encode(), expected.encode()):
        return None
    if not _eval_token_logged:
        logger.warning("eval auth token enabled (development only)")
        _eval_token_logged = True
    return settings.EVAL_USER_ID


def _unauthorized(reason: str) -> HTTPException:
    logger.info("Rejected token: %s", reason)
    return HTTPException(
        status_code=401, detail=INVALID_TOKEN, headers={"WWW-Authenticate": "Bearer"}
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    jwks: JWKSCache = Depends(get_jwks_cache),
) -> str:
    if credentials is None or not credentials.credentials:
        raise _unauthorized("missing bearer token")
    token = credentials.credentials

    eval_user = _eval_user(token)
    if eval_user is not None:
        return eval_user

    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise _unauthorized(f"malformed header: {exc}") from exc

    if header.get("alg") != "RS256":
        raise _unauthorized(f"unexpected alg {header.get('alg')!r}")
    kid = header.get("kid")
    if not kid:
        raise _unauthorized("missing kid")

    try:
        key = await jwks.get_key(kid)
    except KeyNotFound as exc:
        raise _unauthorized(f"unknown kid {kid!r}") from exc
    except JWKSUnavailable as exc:
        logger.error("Could not fetch Clerk JWKS: %s", exc)
        raise HTTPException(status_code=503, detail=PROVIDER_UNAVAILABLE) from exc

    try:
        payload = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            issuer=settings.CLERK_ISSUER_URL,
            leeway=5,
            options={"require": ["exp", "iat", "sub"], "verify_aud": False},
        )
    except jwt.PyJWTError as exc:
        raise _unauthorized(str(exc)) from exc

    azp = payload.get("azp")
    if not azp or azp not in settings.authorized_parties:
        raise _unauthorized(f"azp {azp!r} not allowed")

    user_id = payload.get("sub")
    if not isinstance(user_id, str) or not user_id:
        raise _unauthorized("empty sub")
    return user_id
