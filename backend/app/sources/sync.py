"""One sync run of a source (architecture.md §5).

A run discovers what the source holds now (`DISCOVERERS[type]` returns `Planned` items), queues a
new version of each document whose content may have changed, and removes the documents that left
the source, unless the discovery looks untrustworthy. The API or the scheduler *claims* a run
(`queued`, new `run_id`) and enqueues the task; the task calls `run_sync`, which only continues
while its `run_id` is still the source's current one, so a stale or redelivered task can't overwrite
a newer run.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Protocol

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.database import Database

from app.container import Services
from app.core.config import settings
from app.core.files import CONTENT_TYPE_BY_EXT
from app.core.hosted import documents_left_sync
from app.ingest import state
from app.ingest.extract import extract, text_hash
from app.ingest.pipeline import upload_path
from app.ingest.state import DocumentBusy, upsert_document_sync
from app.ports import TransientError

logger = logging.getLogger(__name__)

# How often a source re-syncs on its schedule; "off" never does.
INTERVALS: dict[str, timedelta | None] = {
    "off": None,
    "daily": timedelta(days=1),
    "weekly": timedelta(days=7),
}
ACTIVE = ("queued", "running")  # a run is claimed or in progress
CHECK_EVERY = 20  # items between "does the source still exist?" checks
# A claimed run whose task never reached the queue.
ENQUEUE_FAILED = ("enqueue_failed", "the sync could not be started; try again")


def next_sync_at(schedule: str, now: datetime) -> datetime | None:
    interval = INTERVALS.get(schedule)
    return now + interval if interval else None


class SyncError(Exception):
    """The source can't be read: the run ends `failed` with this code and message."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Planned:
    """One document a source holds. `content` (Git files) is written next to the uploads and read
    from there by the ingestion pipeline; URLs are fetched by the pipeline."""

    uri: str
    filename: str
    kind: Literal["url", "git"]
    display_url: str | None = None
    content: bytes | None = None
    upload_ext: str | None = None
    crawl_delay_s: float | None = None


@dataclass
class Discovery:
    """What a source holds now. `errors` are problems that make the list possibly incomplete."""

    items: list[Planned]
    errors: list[str] = field(default_factory=list)


@dataclass
class SyncStats:
    found: int = 0
    queued: int = 0
    unchanged: int = 0
    removed: int = 0
    skipped_quota: int = 0
    failed: int = 0


class SyncEnqueuer(Protocol):
    def ingest(self, document_id: str, version: int) -> None: ...

    def delete_document(self, document_id: str) -> None: ...


# (source config, services, most documents to plan, source id) -> what the source holds now.
Discoverer = Callable[[dict, Services, int, str], Discovery]


def _discover_url(config: dict, services: Services, max_items: int, source_id: str) -> Discovery:
    url = config["url"]
    return Discovery([Planned(uri=url, filename=url, kind="url")])


def _discover_sitemap(
    config: dict, services: Services, max_items: int, source_id: str
) -> Discovery:
    from app.api.responses import SitemapSourceConfig  # not at module level: sitemap imports us
    from app.sources import sitemap

    if services.throttle is None:
        raise RuntimeError("no host throttle is configured")
    return sitemap.discover(
        services.fetcher, services.throttle, SitemapSourceConfig.model_validate(config), max_items
    )


def _discover_git(config: dict, services: Services, max_items: int, source_id: str) -> Discovery:
    from app.api.responses import GitSourceConfig  # not at module level: git imports us
    from app.sources import git

    return git.discover_git(
        services.fetcher, GitSourceConfig.model_validate(config), max_items, source_id
    )


DISCOVERERS: dict[str, Discoverer] = {
    "url": _discover_url,
    "sitemap": _discover_sitemap,
    "git": _discover_git,
}


def _claim(source_id: str, now: datetime) -> tuple[dict, dict, str]:
    run_id = uuid.uuid4().hex
    query = {"_id": ObjectId(source_id), "sync.status": {"$nin": list(ACTIVE)}}
    update = {
        "$set": {
            "sync.status": "queued",
            "sync.run_id": run_id,
            "sync.started_at": now,
            "sync.error": None,
        }
    }
    return query, update, run_id


def claim(db: Database, source_id: str, now: datetime) -> str | None:
    """Start a run: the new `run_id`, or None when the source is gone or a run is in progress."""
    if not ObjectId.is_valid(source_id):
        return None
    query, update, run_id = _claim(source_id, now)
    return run_id if db.sources.update_one(query, update).matched_count else None


async def claim_async(db: AsyncDatabase, source_id: str, now: datetime) -> str | None:
    """`claim` for the API's async driver."""
    if not ObjectId.is_valid(source_id):
        return None
    query, update, run_id = _claim(source_id, now)
    result = await db.sources.update_one(query, update)
    return run_id if result.matched_count else None


def _current_run(source_id: str, run_id: str) -> dict:
    return {"_id": ObjectId(source_id), "sync.run_id": run_id, "sync.status": {"$in": list(ACTIVE)}}


def _failed_update(source: dict, run_id: str, code: str, message: str, now: datetime) -> tuple:
    return (
        {"_id": source["_id"], "sync.run_id": run_id},
        {
            "$set": {
                "sync.status": "failed",
                "sync.error": {"code": code, "message": message},
                "sync.next_sync_at": next_sync_at(source["sync"]["schedule"], now),
            }
        },
    )


def mark_failed(
    db: Database, source_id: str, run_id: str, code: str, message: str, now: datetime
) -> bool:
    """End run `run_id` as `failed` (and schedule the next attempt); False if it isn't current."""
    source = db.sources.find_one(_current_run(source_id, run_id), {"sync.schedule": 1})
    if source is None:
        return False
    result = db.sources.update_one(*_failed_update(source, run_id, code, message, now))
    return result.matched_count == 1


async def mark_failed_async(
    db: AsyncDatabase, source_id: str, run_id: str, code: str, message: str, now: datetime
) -> bool:
    """`mark_failed` for the API's async driver."""
    source = await db.sources.find_one(_current_run(source_id, run_id), {"sync.schedule": 1})
    if source is None:
        return False
    result = await db.sources.update_one(*_failed_update(source, run_id, code, message, now))
    return result.matched_count == 1


def _max_items(config: dict) -> int:
    cap = config.get("max_pages") or config.get("max_files") or settings.SOURCE_MAX_DOCUMENTS
    return max(1, min(cap, settings.SOURCE_MAX_DOCUMENTS))


def _content_hash(item: Planned) -> str | None:
    """The text hash the pipeline would store for this item, or None if it can't be read."""
    try:
        content_type = CONTENT_TYPE_BY_EXT.get(item.upload_ext or "md", "text/markdown")
        return text_hash(extract(item.content or b"", content_type, item.uri))
    except Exception:
        return None


def _unchanged(item: Planned, existing: dict | None, source_id: str) -> bool:
    """A Git file whose text is what the source's ready document already says needs no new
    version."""
    return (
        item.content is not None
        and existing is not None
        and existing.get("status") == "ready"
        and existing.get("source_id") == source_id
        and existing.get("content_hash") is not None
        and existing["content_hash"] == _content_hash(item)
    )


def _store(upload_dir: str, document_id: str, version: int, ext: str, content: bytes) -> None:
    path = upload_path(upload_dir, document_id, version, ext)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{uuid.uuid4().hex}.part")
    try:
        partial.write_bytes(content)
        partial.replace(path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


def _hide(db: Database, document_id, enqueue: SyncEnqueuer, now: datetime) -> bool:
    """Hide a document from answers at once and have the worker remove its data."""
    result = db.documents.update_one(
        {"_id": document_id, "status": {"$ne": "deleting"}},
        {"$set": {"status": "deleting", "status_changed_at": now, "updated_at": now}},
    )
    if result.matched_count:
        enqueue.delete_document(str(document_id))
    return bool(result.matched_count)


def _discard_documents(db: Database, source_id: str, enqueue: SyncEnqueuer, now: datetime) -> None:
    """The source was deleted while this run was working: leave none of its documents live."""
    for doc in db.documents.find({"source_id": source_id}, {"_id": 1}):
        _hide(db, doc["_id"], enqueue, now)


def _removal_skipped_reason(
    discovery: Discovery, vanished: list[dict], before: list[dict]
) -> str | None:
    if discovery.errors:
        return f"discovery reported a problem ({discovery.errors[0]})"
    if not discovery.items:
        return "discovery found no documents"
    if len(vanished) * 2 > len(before):
        return "it would remove more than half of this source's documents"
    return None


def _shortfall(discovery: Discovery, items: list[Planned]) -> dict | None:
    """Why an otherwise finished run indexed nothing, or maybe not everything."""
    if not items:
        why = f" ({discovery.errors[0]})" if discovery.errors else ""
        return {"code": "no_documents", "message": f"no documents were found{why}"}
    if discovery.errors:
        return {
            "code": "partial_discovery",
            "message": f"some documents may be missing: {discovery.errors[0]}",
        }
    return None


def run_sync(
    db: Database,
    services: Services,
    source_id: str,
    run_id: str,
    now: datetime,
    enqueue: SyncEnqueuer,
    upload_dir: str,
) -> SyncStats:
    """Run the sync that `claim` started. Returns what it did (all zero for a stale run).

    A `TransientError` from discovery propagates so the task can retry it; the source stays
    `running` and the retry (same `run_id`) continues the run.
    """
    stats = SyncStats()
    oid = ObjectId(source_id)
    source = db.sources.find_one_and_update(
        {"_id": oid, "sync.run_id": run_id, "sync.status": {"$in": list(ACTIVE)}},
        {"$set": {"sync.status": "running", "sync.started_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if source is None:
        return stats  # a stale or redelivered task
    project_id = source["project_id"]
    project = db.projects.find_one(
        {"_id": ObjectId(project_id)}, {"status": 1, "embedder_id": 1, "user_id": 1}
    )
    if project is None or project.get("status") == "deleting":
        return stats  # the project's deletion removes the source
    indexed_with = project.get("embedder_id")
    if indexed_with and indexed_with != services.embedder.id:
        # Its vectors live in another index: a sync would mix two embedders' vectors.
        mark_failed(
            db,
            source_id,
            run_id,
            "embedder_mismatch",
            f"this project was indexed with {indexed_with}; create a new project "
            f"to use {services.embedder.id}",
            now,
        )
        return stats

    max_items = _max_items(source["config"])
    try:
        discovery = DISCOVERERS[source["type"]](source["config"], services, max_items, source_id)
    except SyncError as exc:
        mark_failed(db, source_id, run_id, exc.code, exc.message, now)
        return stats
    except TransientError:
        raise
    except Exception:
        logger.exception("discovery for source %s failed", source_id)
        mark_failed(db, source_id, run_id, "internal", "unexpected error while syncing", now)
        return stats

    items = list({item.uri: item for item in discovery.items}.values())[:max_items]
    stats.found = len(items)
    before = list(
        db.documents.find(
            {"project_id": project_id, "source_id": source_id, "status": {"$ne": "deleting"}},
            {"uri": 1},
        )
    )
    total = db.documents.count_documents({"project_id": project_id})

    for index, item in enumerate(items):
        if index and index % CHECK_EVERY == 0 and not db.sources.count_documents({"_id": oid}):
            _discard_documents(db, source_id, enqueue, now)
            return stats
        existing = db.documents.find_one(
            {"project_id": project_id, "uri": item.uri},
            {"status": 1, "content_hash": 1, "source_id": 1},
        )
        if existing is None and (
            total >= settings.MAX_DOCUMENTS_PER_PROJECT
            or (settings.HOSTED_MODE and documents_left_sync(db, project["user_id"]) == 0)
        ):
            # New documents stop at the project's quota, and on the hosted demo at its creator's
            # allowance (counted afresh: other syncs may be adding too); known ones keep syncing.
            stats.skipped_quota += 1
            continue
        if _unchanged(item, existing, source_id):
            stats.unchanged += 1
            continue
        try:
            document_id, version, created = upsert_document_sync(
                db,
                project_id,
                item.kind,
                item.uri,
                item.filename,
                source_id=source_id,
                display_url=item.display_url,
                upload_ext=item.upload_ext,
                crawl_delay_s=item.crawl_delay_s,
            )
        except DocumentBusy:
            stats.failed += 1  # still being deleted; the next sync picks it up
            continue
        total += created
        if item.content is not None:
            try:
                _store(upload_dir, document_id, version, item.upload_ext or "md", item.content)
            except OSError:
                logger.exception("could not store %s v%d", document_id, version)
                state.fail(db, document_id, version, "internal", "could not store the file")
                stats.failed += 1
                continue
        enqueue.ingest(document_id, version)
        stats.queued += 1

    current = db.sources.find_one({"_id": oid}, {"sync.run_id": 1, "sync.schedule": 1})
    if current is None:
        _discard_documents(db, source_id, enqueue, now)
        return stats
    if current["sync"]["run_id"] != run_id:
        return stats  # superseded by a newer run, which owns the row now

    error = None
    planned = {item.uri for item in items}
    vanished = [doc for doc in before if doc["uri"] not in planned]
    if vanished:
        reason = _removal_skipped_reason(discovery, vanished, before)
        if reason:
            error = {"code": "removal_skipped", "message": f"nothing was removed: {reason}"}
        else:
            stats.removed = sum(_hide(db, doc["_id"], enqueue, now) for doc in vanished)
    error = error or _shortfall(discovery, items)

    result = db.sources.update_one(
        {"_id": oid, "sync.run_id": run_id},
        {
            "$set": {
                "sync.status": "idle",
                "sync.last_synced_at": now,
                "sync.next_sync_at": next_sync_at(current["sync"]["schedule"], now),
                "sync.error": error,
                "sync.stats": asdict(stats),
            }
        },
    )
    if not result.matched_count and db.sources.count_documents({"_id": oid}) == 0:
        _discard_documents(db, source_id, enqueue, now)  # deleted during the last steps
    return stats
