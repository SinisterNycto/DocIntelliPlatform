"""The audit log: who did what to which thing, kept in MongoDB.

Entries hold only the actor's user ID; names come from Clerk when the browser shows them. `label`
is what a person needs to recognise a thing after it is gone (a project name, a file name, a
source address, a token name), so it lives here and nowhere else.
"""

import logging
from datetime import UTC, datetime
from typing import Literal, get_args

from pymongo.asynchronous.database import AsyncDatabase

from app.core.workspace import Principal

logger = logging.getLogger(__name__)

AuditAction = Literal[
    "project.create",
    "project.delete",
    "source.create",
    "source.update",
    "source.sync",
    "source.delete",
    "document.upload",
    "document.delete",
    "token.create",
    "token.revoke",
]
AUDIT_ACTIONS: tuple[str, ...] = get_args(AuditAction)

MAX_LABEL = 300


async def record(
    db: AsyncDatabase,
    who: Principal,
    action: AuditAction,
    target_id: str,
    label: str,
    project_id: str | None = None,
) -> None:
    """Write one entry. Call it after the action succeeded. It never raises: a failed write is
    logged (without the label or the error text, which can quote it) and the action stands."""
    try:
        await db.audit_log.insert_one(
            {
                "org_id": who.org_id,
                "user_id": who.user_id,
                "action": action,
                "target_id": target_id,
                "project_id": project_id,
                "label": label[:MAX_LABEL],
                "at": datetime.now(UTC),
            }
        )
    except Exception as exc:
        logger.error(
            "could not record audit entry %s for %s: %s", action, target_id, type(exc).__name__
        )
