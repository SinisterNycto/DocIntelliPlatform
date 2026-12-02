"""Celery tasks for sources: a sync run, the scheduler that starts due ones, and deletion."""

import logging
from datetime import UTC, datetime

from celery.exceptions import Retry

from app import telemetry
from app.core.config import settings
from app.ingest.deletion import delete_document_data
from app.ports import TransientError
from app.sources.sync import ENQUEUE_FAILED, claim, mark_failed, run_sync
from app.tasks import ingestion, maintenance
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

SYNC_RETRIES = 3


@celery_app.task(bind=True, max_retries=SYNC_RETRIES)
def sync_source(self, source_id: str, run_id: str) -> None:
    """Run one claimed sync. A transient failure retries with backoff, then the run fails."""
    # A retry is the task working as designed, not a failure of the span.
    with telemetry.span("source.sync", expected=(Retry,)) as span:
        db = ingestion.get_sync_db()
        now = datetime.now(UTC)
        try:
            run_sync(
                db,
                ingestion.get_services(),
                source_id,
                run_id,
                now,
                maintenance.CeleryEnqueuer(),
                settings.UPLOAD_DIR,
            )
        except TransientError as exc:
            if self.request.retries >= self.max_retries:
                logger.warning("giving up on source %s: %s", source_id, exc)
                mark_failed(
                    db, source_id, run_id, "transient", "a service kept failing; try again", now
                )
                span.set(outcome="failed")
                span.fail("transient")
                return
            span.set(outcome="retry")
            raise self.retry(exc=exc, countdown=min(300, 10 * 2**self.request.retries)) from exc
        except Exception:
            mark_failed(db, source_id, run_id, "internal", "unexpected error while syncing", now)
            span.set(outcome="failed")
            raise
        span.set(outcome="ok")


@celery_app.task
def sync_due_sources() -> int:
    """Claim and start every source whose schedule says it is due. Returns how many."""
    db = ingestion.get_sync_db()
    now = datetime.now(UTC)
    due = db.sources.find(
        {
            "sync.schedule": {"$ne": "off"},
            "sync.status": {"$in": ["idle", "failed"]},
            "sync.next_sync_at": {"$lte": now},
        },
        {"_id": 1},
    )
    started = 0
    for source in due:
        source_id = str(source["_id"])
        run_id = claim(db, source_id, now)
        if not run_id:
            continue
        try:
            sync_source.delay(source_id, run_id)
        except Exception:
            logger.exception("could not enqueue the sync of source %s", source_id)
            mark_failed(db, source_id, run_id, *ENQUEUE_FAILED, now)
            continue
        started += 1
    logger.info("sync_due_sources: started %d", started)
    return started


@celery_app.task(**maintenance._RETRY)
def delete_source_documents(source_id: str, project_id: str) -> None:
    """Remove the data of every document that belongs to a deleted source."""
    db = ingestion.get_sync_db()
    vectors = ingestion.get_services().vectors
    for doc in db.documents.find({"project_id": project_id, "source_id": source_id}, {"_id": 1}):
        delete_document_data(db, vectors, str(doc["_id"]), upload_dir=settings.UPLOAD_DIR)
