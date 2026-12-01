"""The caller's active workspace, for screens that have no project to read it from."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.auth import get_principal
from app.api.responses import errors
from app.core.workspace import Principal

router = APIRouter()


class WorkspaceOut(BaseModel):
    org_id: str | None
    can_manage: bool


@router.get("", response_model=WorkspaceOut, responses=errors(401))
async def get_workspace(who: Principal = Depends(get_principal)):
    """The active workspace: the organization's ID, or null for the personal one, and whether the
    caller may create projects and change sources and documents in it."""
    return WorkspaceOut(org_id=who.org_id, can_manage=who.can_manage)
