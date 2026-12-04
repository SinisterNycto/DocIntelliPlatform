"""A public liveness check: the API answers once start-up (including model warm-up) is done."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class HealthOut(BaseModel):
    status: Literal["ok"]


@router.get("", response_model=HealthOut)
async def get_health() -> HealthOut:
    """No auth and no database call, so it is cheap to poll."""
    return HealthOut(status="ok")
