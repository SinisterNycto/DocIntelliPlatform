"""Response models shared by the routes: the error shape, 202 payloads and search results."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.core.models import UtcDatetime
from app.services.audit import AuditAction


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


class UploadAccepted(BaseModel):
    """An uploaded file queued for ingestion (`version` is the document's new version)."""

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
    created_at: UtcDatetime
    updated_at: UtcDatetime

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


class AuditEntryOut(BaseModel):
    """`user_id` is the actor; `label` names the thing even after it is deleted."""

    id: str
    user_id: str
    action: AuditAction
    target_id: str
    project_id: str | None = None
    label: str
    at: UtcDatetime

    @classmethod
    def from_mongo(cls, doc: dict) -> "AuditEntryOut":
        return cls(
            id=str(doc["_id"]),
            user_id=doc["user_id"],
            action=doc["action"],
            target_id=doc["target_id"],
            project_id=doc.get("project_id"),
            label=doc["label"],
            at=doc["at"],
        )


class AuditPage(BaseModel):
    items: list[AuditEntryOut]
    next_cursor: str | None = None


class TokenOut(BaseModel):
    """A token as listed: never the token itself or its hash. `prefix` helps tell tokens apart."""

    id: str
    name: str
    prefix: str
    created_at: UtcDatetime
    expires_at: UtcDatetime
    last_used_at: UtcDatetime | None = None

    @classmethod
    def from_mongo(cls, doc: dict) -> "TokenOut":
        return cls(
            id=str(doc["_id"]),
            name=doc["name"],
            prefix=doc["prefix"],
            created_at=doc["created_at"],
            expires_at=doc["expires_at"],
            last_used_at=doc.get("last_used_at"),
        )


class TokenCreated(TokenOut):
    """The only response that carries the token. It cannot be shown again."""

    token: str


class CitationOut(BaseModel):
    n: int
    chunk_id: str
    document_id: str
    label: str
    url: str | None = None
    page: int | None = None
    # Empty for answers stored before the section was kept.
    heading_path: list[str] = []


class FeedbackOut(BaseModel):
    rating: Literal["up", "down"]
    comment: str | None = None
    at: UtcDatetime


class MessageError(BaseModel):
    code: str
    message: str


DocumentStatus = Literal[
    "queued", "fetching", "parsing", "embedding", "indexing", "ready", "failed", "deleting"
]


class DocumentProgress(BaseModel):
    done: int = 0
    total: int = 0


class DocumentOut(BaseModel):
    """A document as the API returns it. Built from the Mongo row with `from_mongo`."""

    id: str
    project_id: str
    source_id: str | None = None
    kind: Literal["url", "upload", "git"]
    filename: str
    url: str | None = None  # the page URL, or the repository page of a Git file
    title: str | None = None
    status: DocumentStatus
    progress: DocumentProgress
    error: MessageError | None = None
    chunk_count: int = 0
    created_at: UtcDatetime
    updated_at: UtcDatetime

    @classmethod
    def from_mongo(cls, doc: dict) -> "DocumentOut":
        kind = doc["kind"]
        url = {"url": doc.get("uri"), "git": doc.get("display_url")}.get(kind)
        return cls(
            id=str(doc["_id"]),
            project_id=doc["project_id"],
            source_id=doc.get("source_id"),
            kind=kind,
            filename=doc.get("filename") or doc.get("uri", ""),
            url=url,
            title=doc.get("title"),
            status=doc["status"],
            progress=DocumentProgress(**(doc.get("progress") or {})),
            error=MessageError(**doc["error"]) if doc.get("error") else None,
            chunk_count=doc.get("chunk_count") or 0,
            created_at=doc["created_at"],
            updated_at=doc.get("updated_at") or doc["created_at"],
        )


SyncStatus = Literal["queued", "running", "idle", "failed"]
SourceType = Literal["url", "sitemap", "git"]


class UrlSourceConfig(BaseModel):
    type: Literal["url"]
    url: str


class SitemapSourceConfig(BaseModel):
    type: Literal["sitemap"]
    url: str
    max_pages: int
    path_prefix: str | None


class GitSourceConfig(BaseModel):
    type: Literal["git"]
    url: str
    ref: str
    paths: list[str]
    max_files: int


SourceConfig = Annotated[
    UrlSourceConfig | SitemapSourceConfig | GitSourceConfig, Field(discriminator="type")
]


class SyncStats(BaseModel):
    """What the last sync did, in documents."""

    found: int = 0
    queued: int = 0
    unchanged: int = 0
    removed: int = 0
    skipped_quota: int = 0
    failed: int = 0


class SyncOut(BaseModel):
    schedule: Literal["off", "daily", "weekly"]
    status: SyncStatus
    last_synced_at: UtcDatetime | None = None
    next_sync_at: UtcDatetime | None = None
    error: MessageError | None = None
    stats: SyncStats


class DocumentCounts(BaseModel):
    """The source's documents (those being deleted are not counted)."""

    total: int = 0
    ready: int = 0
    working: int = 0
    failed: int = 0


class SourceOut(BaseModel):
    id: str
    project_id: str
    type: SourceType
    config: SourceConfig
    sync: SyncOut
    documents: DocumentCounts
    created_at: UtcDatetime

    @classmethod
    def from_mongo(cls, doc: dict, counts: DocumentCounts | None = None) -> "SourceOut":
        sync = doc["sync"]
        return cls(
            id=str(doc["_id"]),
            project_id=doc["project_id"],
            type=doc["type"],
            config=doc["config"],
            sync=SyncOut(
                schedule=sync["schedule"],
                status=sync["status"],
                last_synced_at=sync.get("last_synced_at"),
                next_sync_at=sync.get("next_sync_at"),
                error=MessageError(**sync["error"]) if sync.get("error") else None,
                stats=SyncStats(**(sync.get("stats") or {})),
            ),
            documents=counts or DocumentCounts(),
            created_at=doc["created_at"],
        )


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
    created_at: UtcDatetime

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


class TraceTimings(BaseModel):
    """Milliseconds per stage; a stage that did not run (or was not measured) is null."""

    condense: float | None = None
    embed: float | None = None
    dense: float | None = None
    lexical: float | None = None
    fuse: float | None = None
    fetch: float | None = None
    rerank: float | None = None
    ttft: float | None = None
    total: float | None = None


class TraceCandidateOut(BaseModel):
    chunk_id: str
    document_id: str
    dense_rank: int | None = None
    lexical_rank: int | None = None
    fused_score: float | None = None
    rerank_score: float | None = None
    final_rank: int | None = None
    label: str | None = None


class TraceModels(BaseModel):
    llm: str
    embedder: str
    reranker: str | None = None


class TraceTokens(BaseModel):
    input: int | None = None
    output: int | None = None


class TraceOut(BaseModel):
    message_id: str
    query: str
    retrieval_mode: str
    created_at: UtcDatetime
    timings: TraceTimings
    candidates: list[TraceCandidateOut]
    models: TraceModels
    tokens: TraceTokens

    @classmethod
    def from_mongo(cls, doc: dict, labels: dict[str, str]) -> "TraceOut":
        """`labels` maps document IDs to their labels; candidates of a deleted document get none."""
        tokens = doc.get("tokens") or {}
        models = doc.get("models") or {}
        return cls(
            message_id=str(doc["message_id"]),
            query=doc["query"],
            retrieval_mode=doc["retrieval_mode"],
            created_at=doc["created_at"],
            timings=TraceTimings(**(doc.get("timings") or {})),
            candidates=[
                TraceCandidateOut(**c, label=labels.get(c["document_id"]))
                for c in doc.get("candidates") or []
            ],
            models=TraceModels(
                llm=models.get("llm") or "unknown",
                embedder=models.get("embedder") or "unknown",
                reranker=models.get("reranker"),
            ),
            tokens=TraceTokens(input=tokens.get("in"), output=tokens.get("out")),
        )


class FeedbackItem(BaseModel):
    message_id: str
    thread_id: str
    question: str
    answer: str
    citations: list[CitationOut]
    grounded: bool | None = None
    rating: Literal["up", "down"]
    comment: str | None = None
    at: UtcDatetime
    query: str | None = None


class FeedbackPage(BaseModel):
    items: list[FeedbackItem]
    next_cursor: str | None = None


class ChunkOut(BaseModel):
    chunk_id: str
    document_id: str
    text: str
    heading_path: list[str]
    page: int | None = None
    label: str
    url: str | None = None
    active: bool
