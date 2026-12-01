"""Read the audit log. There is no route that changes or deletes an entry."""

from fastapi import APIRouter, Depends, Query

from app.api.auth import get_principal
from app.api.deps import require_manage
from app.api.pagination import before, encode_cursor
from app.api.responses import AuditEntryOut, AuditPage, errors
from app.core.database import get_db
from app.core.workspace import Principal

router = APIRouter()


@router.get("", response_model=AuditPage, responses=errors(400, 401, 403))
async def list_audit(
    who: Principal = Depends(get_principal),
    db=Depends(get_db),
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
):
    """Newest first. In an organization: every member's entries, for admins only. In a personal
    workspace: the caller's own."""
    if who.org_id is not None:
        require_manage(who)
        scope: dict = {"org_id": who.org_id}
    else:
        # `None` also matches entries with no `org_id` field.
        scope = {"org_id": None, "user_id": who.user_id}
    rows = [
        row
        async for row in db.audit_log.find({**scope, **before("at", cursor)})
        .sort([("at", -1), ("_id", -1)])
        .limit(limit + 1)
    ]
    page = rows[:limit]
    next_cursor = encode_cursor(page[-1]["at"], page[-1]["_id"]) if len(rows) > limit else None
    return AuditPage(items=[AuditEntryOut.from_mongo(row) for row in page], next_cursor=next_cursor)
