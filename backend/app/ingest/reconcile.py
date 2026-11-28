"""Hourly self-healing (architecture.md §5): resume work a crashed worker or a lost message left.

- documents stuck in a working state → re-enqueued, or `failed` after INGEST_MAX_ATTEMPTS
  (`queued` ones only after INGEST_QUEUED_STUCK_HOURS: a backlog is not a stuck run)
- documents and projects stuck in `deleting` → deletion re-enqueued
- source syncs stuck in `running`, or in `queued` past INGEST_QUEUED_STUCK_HOURS → `failed`
  ("stuck"), so the schedule retries them
- documents whose source no longer exists → deleted (a source deletion that lost its message)
- vector namespaces whose project no longer exists → dropped

Assumes one Pinecone index per environment (PINECONE_INDEX_PREFIX), so every app namespace in
the index belongs to this database. Namespaces that aren't project IDs are left alone.
"""

from datetime import datetime, timedelta
from typing import Protocol

from bson import ObjectId
from pymongo.database import Database

from app.core.config import settings
from app.ingest import state
from app.ingest.deletion import remove_uploads
from app.ports import VectorIndex
from app.sources.sync import mark_failed


class Enqueuer(Protocol):
    def ingest(self, document_id: str, version: int) -> None: ...

    def delete_document(self, document_id: str) -> None: ...

    def delete_project(self, project_id: str) -> None: ...


def reconcile(
    db: Database,
    vectors: VectorIndex,
    now: datetime,
    enqueue: Enqueuer,
    upload_dir: str | None = None,
) -> dict:
    cutoff = now - timedelta(minutes=settings.INGEST_STUCK_MINUTES)
    counts = dict.fromkeys(
        (
            "retried",
            "failed",
            "deleting_documents",
            "deleting_projects",
            "orphan_namespaces",
            "stuck_sources",
            "orphan_documents",
        ),
        0,
    )

    running = [s for s in state.WORKING if s != "queued"]
    queued_cutoff = now - timedelta(hours=settings.INGEST_QUEUED_STUCK_HOURS)
    stuck = db.documents.find(
        {
            "$or": [
                {"status": {"$in": running}, "status_changed_at": {"$lt": cutoff}},
                {"status": "queued", "status_changed_at": {"$lt": queued_cutoff}},
            ]
        }
    )
    for doc in stuck:
        document_id, version = str(doc["_id"]), doc["version"]
        if doc.get("attempts", 0) >= settings.INGEST_MAX_ATTEMPTS:
            if state.fail(db, document_id, version, "stuck", "ingestion stopped responding"):
                counts["failed"] += 1
                if upload_dir:
                    remove_uploads(upload_dir, document_id)
            continue
        claimed = db.documents.update_one(
            {"_id": doc["_id"], "version": version, "status": doc["status"]},
            {"$inc": {"attempts": 1}, "$set": {"status_changed_at": now}},
        )
        if claimed.matched_count:
            enqueue.ingest(document_id, version)
            counts["retried"] += 1

    deleting_projects = {
        str(p["_id"])
        for p in db.projects.find({"status": "deleting"}, {"_id": 1, "deleting_since": 1})
    }
    for project in db.projects.find(
        {
            "status": "deleting",
            "$or": [{"deleting_since": {"$lt": cutoff}}, {"deleting_since": None}],
        },
        {"_id": 1},
    ):
        enqueue.delete_project(str(project["_id"]))
        counts["deleting_projects"] += 1

    for doc in db.documents.find(
        {"status": "deleting", "status_changed_at": {"$lt": cutoff}}, {"project_id": 1}
    ):
        if doc["project_id"] in deleting_projects:
            continue  # the project's deletion removes it
        enqueue.delete_document(str(doc["_id"]))
        counts["deleting_documents"] += 1

    for source in db.sources.find(
        {
            "$or": [
                {"sync.status": "running", "sync.started_at": {"$lt": cutoff}},
                {"sync.status": "queued", "sync.started_at": {"$lt": queued_cutoff}},
            ]
        },
        {"sync.run_id": 1},
    ):
        message = "the sync stopped responding"
        if mark_failed(db, str(source["_id"]), source["sync"]["run_id"], "stuck", message, now):
            counts["stuck_sources"] += 1

    source_ids = db.documents.distinct("source_id", {"source_id": {"$type": "string"}})
    valid = [ObjectId(i) for i in source_ids if ObjectId.is_valid(i)]
    live_sources = {str(s["_id"]) for s in db.sources.find({"_id": {"$in": valid}}, {"_id": 1})}
    orphan_sources = [i for i in source_ids if i not in live_sources]
    for doc in db.documents.find(
        {"source_id": {"$in": orphan_sources}, "status": {"$ne": "deleting"}}, {"project_id": 1}
    ):
        if doc["project_id"] in deleting_projects:
            continue  # the project's deletion removes it
        db.documents.update_one(
            {"_id": doc["_id"], "status": {"$ne": "deleting"}},
            {"$set": {"status": "deleting", "status_changed_at": now, "updated_at": now}},
        )
        enqueue.delete_document(str(doc["_id"]))
        counts["orphan_documents"] += 1

    for namespace in vectors.list_namespaces():
        if not ObjectId.is_valid(namespace):
            continue
        if db.projects.find_one({"_id": ObjectId(namespace)}, {"_id": 1}) is None:
            vectors.delete_namespace(namespace)
            counts["orphan_namespaces"] += 1
    return counts
