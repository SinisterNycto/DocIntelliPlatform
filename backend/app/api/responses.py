"""Response models shared by the routes: the error shape, 202 payloads and search results."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    """What every declared 4xx/5xx returns (`detail`; `request_id` when the request has one)."""

    detail: str
    request_id: str | None = None


def errors(*codes: int) -> dict[int | str, dict]:
    """`responses=` entries that document `codes` as `ErrorResponse` in the OpenAPI schema."""
    return {code: {"model": ErrorResponse} for code in codes}


def json_errors(*codes: int) -> dict[int | str, dict]:
    """Like `errors`, for a route whose response class is not JSON (an event stream): the
    declared errors are still JSON bodies."""
    return {
        code: {
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/ErrorResponse"}}
            }
        }
        for code in codes
    }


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


class ThreadOut(BaseModel):
    id: str
    project_id: str
    title: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_mongo(cls, doc: dict) -> "ThreadOut":
        return cls(
            id=str(doc["_id"]),
            project_id=doc["project_id"],
            title=doc["title"],
            created_at=doc["created_at"],
            updated_at=doc["updated_at"],
        )


class ThreadPage(BaseModel):
    items: list[ThreadOut]
    next_cursor: str | None = None


class CitationOut(BaseModel):
    n: int
    chunk_id: str
    document_id: str
    label: str
    url: str | None = None
    page: int | None = None


class FeedbackOut(BaseModel):
    rating: Literal["up", "down"]
    comment: str | None = None
    at: datetime


class MessageError(BaseModel):
    code: str
    message: str


class MessageOut(BaseModel):
    id: str
    thread_id: str
    role: Literal["user", "assistant"]
    content: str
    citations: list[CitationOut]
    grounded: bool | None = None
    status: Literal["complete", "error", "incomplete"]
    error: MessageError | None = None
    feedback: FeedbackOut | None = None
    has_trace: bool
    created_at: datetime

    @classmethod
    def from_mongo(cls, doc: dict) -> "MessageOut":
        return cls(
            id=str(doc["_id"]),
            thread_id=doc["thread_id"],
            role=doc["role"],
            content=doc.get("content") or "",
            citations=[CitationOut(**c) for c in doc.get("citations") or []],
            grounded=doc.get("grounded"),
            status=doc.get("status") or "complete",
            error=doc.get("error"),
            feedback=doc.get("feedback"),
            has_trace=doc.get("trace_id") is not None,
            created_at=doc["created_at"],
        )


class MessagePage(BaseModel):
    items: list[MessageOut]
    next_cursor: str | None = None
