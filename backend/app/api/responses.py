"""Response models shared by the routes: the error shape, 202 payloads and search results."""

from typing import Literal

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    """What every declared 4xx/5xx returns (`detail`; `request_id` when the request has one)."""

    detail: str
    request_id: str | None = None


def errors(*codes: int) -> dict[int | str, dict]:
    """`responses=` entries that document `codes` as `ErrorResponse` in the OpenAPI schema."""
    return {code: {"model": ErrorResponse} for code in codes}


class AcceptedResponse(BaseModel):
    status: Literal["accepted"] = "accepted"
    message: str


class IngestAccepted(BaseModel):
    """A document queued for ingestion (URL or upload)."""

    message: str
    document_id: str
    version: int


class SourceRef(BaseModel):
    label: str
    url: str | None = None
    page: int | None = None


class SearchHit(BaseModel):
    rank: int
    chunk_id: str
    text: str
    score: float
    source: SourceRef


class SearchResponse(BaseModel):
    results: list[SearchHit]
