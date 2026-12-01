"""Access tokens for the MCP server: `dik_<8>_<43>`, from a CSPRNG.

Only the SHA-256 of the whole token and its 8-character prefix are stored, so the token is shown
once, when it is created, and never again. A token is bound to the workspace it was created in
(`org_id`, or none for a personal one) and is never accepted by the REST API: `get_principal`
only knows Clerk session tokens (and the development eval token).
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.core.workspace import Principal

SCHEME = "dik_"
PREFIX_LEN = 8
SECRET_LEN = 43  # secrets.token_urlsafe(32)
TOKEN_LEN = len(SCHEME) + PREFIX_LEN + 1 + SECRET_LEN
MAX_ACTIVE_TOKENS = 10
# `last_used_at` is refreshed at most this often, so a busy client doesn't write on every call.
LAST_USED_RESOLUTION = timedelta(minutes=1)

_FORMAT = re.compile(rf"dik_[A-Za-z0-9_-]{{{PREFIX_LEN}}}_[A-Za-z0-9_-]{{{SECRET_LEN}}}")


class TokenLimitReached(Exception):
    """The caller already has MAX_ACTIVE_TOKENS active tokens in this workspace."""


@dataclass(frozen=True)
class TokenIdentity:
    token_id: str
    user_id: str
    org_id: str | None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def workspace_filter(who: Principal) -> dict:
    """The caller's own tokens in the active workspace (`org_id: None` is a personal one)."""
    return {"user_id": who.user_id, "org_id": who.org_id}


def active_filter(now: datetime | None = None) -> dict:
    """Not revoked and not expired. The list shows these and the limit counts these."""
    return {"revoked_at": None, "expires_at": {"$gt": now or _now()}}


async def create_token(
    db: AsyncDatabase, who: Principal, name: str, expires_in_days: int
) -> tuple[str, dict]:
    """Store a new token and return `(plaintext token, stored row)`. The plaintext leaves this
    function only through the return value: it is not logged and not stored."""
    now = _now()
    if (
        await db.api_tokens.count_documents({**workspace_filter(who), **active_filter(now)})
        >= MAX_ACTIVE_TOKENS
    ):
        raise TokenLimitReached
    while True:
        prefix = secrets.token_urlsafe(6)  # 8 characters
        token = f"{SCHEME}{prefix}_{secrets.token_urlsafe(32)}"
        row = {
            "user_id": who.user_id,
            "org_id": who.org_id,
            "name": name,
            "prefix": prefix,
            "sha256_hash": _hash(token),
            "scopes": ["read"],
            "created_at": now,
            "expires_at": now + timedelta(days=expires_in_days),
            "last_used_at": None,
            "revoked_at": None,
        }
        try:
            row["_id"] = (await db.api_tokens.insert_one(row)).inserted_id
        except DuplicateKeyError:
            continue  # the prefix is taken (a 1 in 2^48 chance): draw again
        return token, row


async def verify_token(db: AsyncDatabase, presented: str) -> TokenIdentity | None:
    """Who a presented token belongs to, or None for anything that is not a live token: wrong
    shape, unknown prefix, wrong secret, revoked or expired. The caller answers all of these the
    same way. For an organization token the caller must still check membership."""
    if not isinstance(presented, str) or len(presented) != TOKEN_LEN:
        return None
    if _FORMAT.fullmatch(presented) is None:
        return None
    prefix = presented[len(SCHEME) : len(SCHEME) + PREFIX_LEN]
    now = _now()
    row = await db.api_tokens.find_one({"prefix": prefix, **active_filter(now)})
    if row is None:
        return None
    if not hmac.compare_digest(_hash(presented).encode(), str(row["sha256_hash"]).encode()):
        return None
    await db.api_tokens.update_one(
        {
            "_id": row["_id"],
            "$or": [{"last_used_at": None}, {"last_used_at": {"$lt": now - LAST_USED_RESOLUTION}}],
        },
        {"$set": {"last_used_at": now}},
    )
    return TokenIdentity(token_id=str(row["_id"]), user_id=row["user_id"], org_id=row.get("org_id"))
