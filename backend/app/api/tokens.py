"""Manage the caller's own access tokens (Clerk session only; a token cannot manage tokens)."""

from datetime import UTC, datetime

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.auth import get_principal
from app.api.responses import TokenCreated, TokenOut, errors
from app.api.schemas import TokenCreate
from app.core.config import settings
from app.core.database import get_db
from app.core.workspace import Principal
from app.services import audit
from app.services.tokens import (
    TokenLimitReached,
    active_filter,
    create_token,
    workspace_filter,
)

router = APIRouter()

TOKEN_NOT_FOUND = "token not found"  # noqa: S105 - an error message, not a secret


@router.get("", response_model=list[TokenOut], responses=errors(401))
async def list_tokens(who: Principal = Depends(get_principal), db=Depends(get_db)):
    """Your active tokens in this workspace, newest first (revoked and expired ones are gone)."""
    rows = db.api_tokens.find({**workspace_filter(who), **active_filter()}).sort(
        [("created_at", -1), ("_id", -1)]
    )
    return [TokenOut.from_mongo(row) async for row in rows]


@router.post("", status_code=201, response_model=TokenCreated, responses=errors(400, 401, 403))
async def create(
    body: TokenCreate,
    response: Response,
    who: Principal = Depends(get_principal),
    db=Depends(get_db),
):
    """Create a token for MCP clients. The response is the only time it is shown."""
    if who.org_id is not None and not settings.CLERK_SECRET_KEY:
        raise HTTPException(
            status_code=400, detail="organization tokens need CLERK_SECRET_KEY to be set"
        )
    try:
        token, row = await create_token(db, who, body.name, body.expires_in_days)
    except TokenLimitReached:
        raise HTTPException(status_code=403, detail="token limit reached") from None
    await audit.record(db, who, "token.create", str(row["_id"]), row["name"])
    response.headers["Cache-Control"] = "no-store"  # the plaintext token is in this response
    return TokenCreated(token=token, **TokenOut.from_mongo(row).model_dump())


@router.delete("/{token_id}", status_code=204, responses=errors(401, 404))
async def revoke(token_id: str, who: Principal = Depends(get_principal), db=Depends(get_db)):
    """Revoke one of your tokens. It stops working at once."""
    if not ObjectId.is_valid(token_id):
        raise HTTPException(status_code=404, detail=TOKEN_NOT_FOUND)
    row = await db.api_tokens.find_one_and_update(
        {"_id": ObjectId(token_id), **workspace_filter(who), **active_filter()},
        {"$set": {"revoked_at": datetime.now(UTC)}},
    )
    if row is None:
        raise HTTPException(status_code=404, detail=TOKEN_NOT_FOUND)
    await audit.record(db, who, "token.revoke", token_id, row["name"])
    return Response(status_code=204)
