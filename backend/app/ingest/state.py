"""Document state machine (architecture.md §4, §5).

queued → fetching → parsing → embedding → indexing → ready; `failed` from any working state;
`deleting` from any state. Every worker-side transition is conditional on the document still
being at `version` and not `deleting`, so a superseded or deleted run can never write over a
newer one. Those functions return False when nothing matched, and the caller stops.
"""

from datetime import UTC, datetime

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

WORKING = ("queued", "fetching", "parsing", "embedding", "indexing")


class DocumentBusy(Exception):
    """The document is being deleted and can't be re-ingested yet."""


def _now() -> datetime:
    return datetime.now(UTC)


async def upsert_document(
    db: AsyncDatabase, project_id: str, kind: str, uri: str, filename: str
) -> tuple[str, int, bool]:
    """Create the document or queue a new version of it. Returns (id, version, created)."""
    now = _now()
    update = {
        "$inc": {"version": 1},
        "$set": {
            "status": "queued",
            "progress": {"done": 0, "total": 0},
            "error": None,
            "attempts": 0,
            "crashes": 0,
            "updated_at": now,
            "status_changed_at": now,
        },
        "$unset": {"in_flight": ""},
        "$setOnInsert": {
            "kind": kind,
            "filename": filename,
            "title": None,
            "content_hash": None,
            "active_version": None,
            "chunk_count": 0,
            "bytes": 0,
            "created_at": now,
        },
    }
    existing = await db.documents.find_one({"project_id": project_id, "uri": uri}, {"status": 1})
    if existing and existing["status"] == "deleting":
        raise DocumentBusy(uri)
    for _ in range(2):  # a concurrent first insert of the same uri loses once, then updates
        try:
            doc = await db.documents.find_one_and_update(
                {"project_id": project_id, "uri": uri, "status": {"$ne": "deleting"}},
                update,
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError:
            existing = await db.documents.find_one({"project_id": project_id, "uri": uri})
            if existing and existing["status"] == "deleting":
                raise DocumentBusy(uri) from None
            continue
        return str(doc["_id"]), doc["version"], doc["version"] == 1
    raise DocumentBusy(uri)


def _guard(document_id: str, version: int) -> dict:
    return {"_id": ObjectId(document_id), "version": version, "status": {"$ne": "deleting"}}


def _set(db: Database, document_id: str, version: int, fields: dict) -> bool:
    now = _now()
    if "status" in fields:
        fields = {**fields, "status_changed_at": now}
    result = db.documents.update_one(
        _guard(document_id, version), {"$set": {**fields, "updated_at": now}}
    )
    return result.matched_count == 1


def advance(
    db: Database, document_id: str, version: int, status: str, total: int | None = None
) -> bool:
    fields: dict = {"status": status}
    if total is not None:
        fields["progress"] = {"done": 0, "total": total}
    return _set(db, document_id, version, fields)


def set_progress(db: Database, document_id: str, version: int, done: int) -> bool:
    return _set(db, document_id, version, {"progress.done": done})


def commit(
    db: Database,
    document_id: str,
    version: int,
    chunk_count: int,
    content_hash: str,
    size_bytes: int = 0,
    title: str | None = None,
) -> bool:
    fields = {
        "status": "ready",
        "active_version": version,
        "chunk_count": chunk_count,
        "content_hash": content_hash,
        "bytes": size_bytes,
        "error": None,
    }
    if title:
        fields["title"] = title
    return _set(db, document_id, version, fields)


def mark_skipped(db: Database, document_id: str, version: int) -> bool:
    """Content unchanged since the active version: ready again, nothing re-indexed."""
    return _set(db, document_id, version, {"status": "ready", "error": None})


def fail(db: Database, document_id: str, version: int, code: str, message: str) -> bool:
    return _set(
        db, document_id, version, {"status": "failed", "error": {"code": code, "message": message}}
    )


def begin_run(db: Database, document_id: str, version: int) -> int:
    """Mark a run as in flight and return how many earlier runs were killed mid-way.

    Every normal exit calls `end_run`, so a marker still set at the start means the previous
    delivery died (e.g. the worker was killed for running out of memory) and Celery redelivered it.
    """
    previous = db.documents.find_one_and_update(
        _guard(document_id, version), {"$set": {"in_flight": True}}
    )
    if previous is None:
        return 0
    if not previous.get("in_flight"):
        return previous.get("crashes", 0)
    updated = db.documents.find_one_and_update(
        _guard(document_id, version),
        {"$inc": {"crashes": 1}},
        return_document=ReturnDocument.AFTER,
    )
    return updated["crashes"] if updated else 0


def end_run(db: Database, document_id: str, version: int) -> None:
    db.documents.update_one(
        {"_id": ObjectId(document_id), "version": version}, {"$unset": {"in_flight": ""}}
    )
