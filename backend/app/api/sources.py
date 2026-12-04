"""Sources: places documents come from, kept in sync on a schedule (architecture.md §5)."""

import asyncio
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.api.auth import get_principal
from app.api.deps import (
    ensure_index_matches,
    get_managed_project,
    get_managed_source,
    get_owned_source,
    get_workspace_project,
    ingest_limit,
    load_project,
)
from app.api.responses import AcceptedResponse, DocumentCounts, SourceOut, errors
from app.api.schemas import SourceCreate, SourceUpdate
from app.container import Services, get_services
from app.core.config import settings
from app.core.database import get_db
from app.core.hosted import require_documents_left
from app.core.net import UnsafeURLError, assert_public_http_url
from app.core.ratelimit import rate_limit
from app.core.workspace import Principal
from app.ingest import state
from app.services import audit
from app.sources import git
from app.sources.sync import (
    ENQUEUE_FAILED,
    claim_async,
    mark_failed_async,
    next_sync_at,
)
from app.tasks import enqueue

router = APIRouter()

sync_limit = Depends(rate_limit("source_sync", limit=6, window_s=3600))


def clamp_caps(config: dict) -> dict:
    """A copy of `config` with the per-source document caps limited to SOURCE_MAX_DOCUMENTS.

    Clamped here rather than in the request schema so the OpenAPI snapshot doesn't depend on
    settings.
    """
    capped = dict(config)
    for field in ("max_pages", "max_files"):
        if capped.get(field) is not None:
            capped[field] = min(capped[field], settings.SOURCE_MAX_DOCUMENTS)
    return capped


def _source_key(config: dict) -> str:
    """What makes two sources of a project the same one. A Git source is its repository and ref,
    however the URL is spelled."""
    if config["type"] == "git":
        repo = git.parse_repo_url(config["url"], config["ref"], settings.GIT_HOSTS)
        return f"git:{repo.host}/{repo.owner}/{repo.repo}@{repo.ref}"
    return f"{config['type']}:{config['url']}"


def _source_label(source: dict) -> str:
    return source["config"]["url"]


async def _counts(db, match: dict) -> dict[str, DocumentCounts]:
    """Document counts per source ID, from one pass over the matching documents. Documents being
    deleted are not counted."""
    pipeline = [
        {"$match": {**match, "status": {"$ne": "deleting"}}},
        {"$group": {"_id": {"source": "$source_id", "status": "$status"}, "n": {"$sum": 1}}},
    ]
    counts: dict[str, DocumentCounts] = {}
    async for row in await db.documents.aggregate(pipeline):
        entry = counts.setdefault(row["_id"]["source"], DocumentCounts())
        status, n = row["_id"]["status"], row["n"]
        entry.total += n
        if status == "ready":
            entry.ready += n
        elif status == "failed":
            entry.failed += n
        elif status in state.WORKING:
            entry.working += n
    return counts


async def _source_out(db, source: dict) -> SourceOut:
    source_id = str(source["_id"])
    counts = await _counts(db, {"project_id": source["project_id"], "source_id": source_id})
    return SourceOut.from_mongo(source, counts.get(source_id))


@router.post(
    "/projects/{project_id}/sources",
    status_code=202,
    response_model=SourceOut,
    responses=errors(400, 401, 403, 404, 409, 429),
    dependencies=[ingest_limit],
)
async def create_source(
    body: SourceCreate,
    project: dict = Depends(get_managed_project),
    who: Principal = Depends(get_principal),
    db=Depends(get_db),
    services: Services = Depends(get_services),
):
    """Add a source and start its first sync."""
    ensure_index_matches(project, services)  # never mix two embedders' vectors in one project
    project_id = str(project["_id"])
    config = clamp_caps(body.model_dump(mode="json", exclude={"schedule"}))
    if settings.HOSTED_MODE:
        # A URL source adds one document; the others may add up to their cap.
        left = await require_documents_left(db, who.user_id)
        for field in ("max_pages", "max_files"):
            if config.get(field) is not None:
                config[field] = min(config[field], left)
    if urlsplit(config["url"]).username is not None or urlsplit(config["url"]).password is not None:
        raise HTTPException(status_code=400, detail="url must not contain credentials")
    if config["type"] == "git":
        # The user's URL is only parsed; the archive URL we build from it is fetched (and
        # SSRF-checked) by the sync.
        try:
            key = _source_key(config)
        except git.UnsupportedHostError as exc:
            raise HTTPException(status_code=400, detail="unsupported git host") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid repository url") from exc
    else:
        key = _source_key(config)
        try:
            await asyncio.to_thread(assert_public_http_url, config["url"])
        except UnsafeURLError as exc:
            raise HTTPException(
                status_code=400, detail="url must be a public http(s) address"
            ) from exc

    already = HTTPException(status_code=409, detail="this source already exists")
    if await db.sources.find_one({"project_id": project_id, "key": key}, {"_id": 1}):
        raise already
    if (
        await db.sources.count_documents({"project_id": project_id})
        >= settings.MAX_SOURCES_PER_PROJECT
    ):
        raise HTTPException(status_code=403, detail="source limit reached")

    now = datetime.now(UTC)
    run_id = uuid.uuid4().hex
    row = {
        "project_id": project_id,
        "user_id": who.user_id,  # who added it; access goes by project
        "type": config["type"],
        "key": key,
        "config": config,
        "sync": {
            "schedule": body.schedule,
            "status": "queued",  # the first run is claimed here
            "run_id": run_id,
            "started_at": now,
            "last_synced_at": None,
            "next_sync_at": None,
            "error": None,
            "stats": {},
        },
        "created_at": now,
    }
    try:
        await db.sources.insert_one(row)
    except DuplicateKeyError as exc:
        raise already from exc
    try:
        await enqueue.enqueue_sync_source(str(row["_id"]), run_id)
    except Exception:
        await db.sources.delete_one({"_id": row["_id"]})  # so that trying again is not a 409
        raise
    await audit.record(db, who, "source.create", str(row["_id"]), config["url"], project_id)
    return SourceOut.from_mongo(row)


@router.get(
    "/projects/{project_id}/sources",
    response_model=list[SourceOut],
    responses=errors(401, 404),
)
async def list_sources(project: dict = Depends(get_workspace_project), db=Depends(get_db)):
    """The project's sources, newest first (at most the per-project source limit)."""
    project_id = str(project["_id"])
    counts = await _counts(db, {"project_id": project_id, "source_id": {"$type": "string"}})
    cursor = db.sources.find({"project_id": project_id}).sort("created_at", -1)
    return [SourceOut.from_mongo(s, counts.get(str(s["_id"]))) async for s in cursor]


@router.get("/sources/{source_id}", response_model=SourceOut, responses=errors(401, 404))
async def get_source(source: dict = Depends(get_owned_source), db=Depends(get_db)):
    return await _source_out(db, source)


@router.patch("/sources/{source_id}", response_model=SourceOut, responses=errors(401, 403, 404))
async def update_source(
    body: SourceUpdate,
    source: dict = Depends(get_managed_source),
    who: Principal = Depends(get_principal),
    db=Depends(get_db),
):
    """Change how often the source re-syncs; the next run is counted from now."""
    updated = await db.sources.find_one_and_update(
        {"_id": source["_id"]},
        {
            "$set": {
                "sync.schedule": body.schedule,
                "sync.next_sync_at": next_sync_at(body.schedule, datetime.now(UTC)),
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:  # deleted a moment ago
        raise HTTPException(status_code=404, detail="source not found")
    await audit.record(
        db, who, "source.update", str(source["_id"]), _source_label(source), source["project_id"]
    )
    return await _source_out(db, updated)


@router.post(
    "/sources/{source_id}/sync",
    status_code=202,
    response_model=SourceOut,
    responses=errors(401, 403, 404, 409, 429),
    dependencies=[sync_limit],
)
async def sync_source_now(
    source: dict = Depends(get_managed_source),
    who: Principal = Depends(get_principal),
    db=Depends(get_db),
    services: Services = Depends(get_services),
):
    """Start a sync now instead of waiting for the schedule."""
    project = await load_project(db, source["project_id"], who)
    ensure_index_matches(project, services)
    source_id = str(source["_id"])
    run_id = await claim_async(db, source_id, datetime.now(UTC))
    if run_id is None:
        raise HTTPException(status_code=409, detail="a sync is already running")
    try:
        await enqueue.enqueue_sync_source(source_id, run_id)
    except Exception:
        # Nothing will run it: don't leave the source "queued".
        await mark_failed_async(db, source_id, run_id, *ENQUEUE_FAILED, datetime.now(UTC))
        raise
    await audit.record(
        db, who, "source.sync", source_id, _source_label(source), source["project_id"]
    )
    return await _source_out(db, await db.sources.find_one({"_id": source["_id"]}))


@router.delete(
    "/sources/{source_id}",
    status_code=202,
    response_model=AcceptedResponse,
    responses=errors(401, 403, 404),
)
async def delete_source(
    source: dict = Depends(get_managed_source),
    who: Principal = Depends(get_principal),
    db=Depends(get_db),
):
    """Delete the source and every document it brought in."""
    source_id, project_id = str(source["_id"]), source["project_id"]
    # Hidden from answers and search at once; the worker removes vectors and chunks.
    now = datetime.now(UTC)
    await db.documents.update_many(
        {"project_id": project_id, "source_id": source_id, "status": {"$ne": "deleting"}},
        {"$set": {"status": "deleting", "status_changed_at": now, "updated_at": now}},
    )
    await db.sources.delete_one({"_id": source["_id"]})
    await enqueue.enqueue_delete_source_documents(source_id, project_id)
    await audit.record(db, who, "source.delete", source_id, _source_label(source), project_id)
    return AcceptedResponse(message="source deletion started")
