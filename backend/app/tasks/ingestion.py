"""Celery tasks for the ingest queue: thin wrappers around app/ingest/."""

import logging
from functools import cache

import pymongo
from bson import ObjectId
from celery.exceptions import Retry

from app import container, telemetry
from app.core.config import settings
from app.ingest import state
from app.ingest.deletion import purge_version, remove_uploads
from app.ingest.pipeline import run_ingestion
from app.ports import TransientError
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@cache
def get_sync_db():
    """Celery workers use the sync driver; the client is created on first use."""
    return pymongo.MongoClient(settings.MONGODB_URI)[settings.DATABASE_NAME]


def get_services():
    return container.get_services()


def _remove_upload(document_id: str, version: int) -> None:
    remove_uploads(settings.UPLOAD_DIR, document_id, version)


@celery_app.task(bind=True, max_retries=settings.INGEST_MAX_ATTEMPTS)
def ingest_document(self, document_id: str, version: int) -> str:
    """Ingest one version of a document. Transient failures retry with exponential backoff.

    A run that kills the worker is redelivered (acks_late); `begin_run` counts those, and after
    INGEST_MAX_ATTEMPTS the document fails instead of crashing the worker forever.
    """
    # A retry is the task working as designed, not a failure of the span.
    with telemetry.span("ingest.task", expected=(Retry,), document_id=document_id) as span:
        try:
            outcome = _run(self, document_id, version)
        except Retry:
            span.set(outcome="retry")
            raise
        span.set(outcome=outcome)
        if outcome == "failed":  # handled (the document is marked failed), but it did fail
            span.fail()
        telemetry.record("ingest.documents", 1, outcome=outcome)
        return outcome


def _run(self, document_id: str, version: int) -> str:
    """The task body; returns the outcome (`ready`, `skipped`, `failed` or `superseded`)."""
    db = get_sync_db()
    if state.begin_run(db, document_id, version) >= settings.INGEST_MAX_ATTEMPTS:
        logger.error("%s v%d crashed the worker repeatedly; giving up", document_id, version)
        state.fail(
            db,
            document_id,
            version,
            "worker_crashed",
            "processing this document kept crashing the worker; it may be too large",
        )
        state.end_run(db, document_id, version)
        _remove_upload(document_id, version)
        return "failed"
    try:
        return _ingest(self, db, document_id, version)
    finally:
        state.end_run(db, document_id, version)


def _ingest(self, db, document_id: str, version: int) -> str:
    try:
        outcome = run_ingestion(db, get_services(), document_id, version, settings.UPLOAD_DIR)
    except TransientError as exc:
        if self.request.retries >= self.max_retries:
            logger.warning("giving up on %s v%d: %s", document_id, version, exc)
            state.fail(db, document_id, version, "transient", "a service kept failing; try again")
            _remove_upload(document_id, version)
            return "failed"
        raise self.retry(exc=exc, countdown=min(300, 10 * 2**self.request.retries)) from exc
    except Exception:
        logger.exception("unexpected error ingesting %s v%d", document_id, version)
        state.fail(db, document_id, version, "internal", "unexpected error while ingesting")
        _remove_upload(document_id, version)
        return "failed"

    _remove_upload(document_id, version)
    if outcome.status == "ready" and outcome.previous_version is not None:
        purge_document_version.delay(document_id, outcome.previous_version)
    return outcome.status


@celery_app.task
def purge_document_version(document_id: str, version: int) -> None:
    """Remove a replaced version's chunks and vectors (never the active one)."""
    db = get_sync_db()
    doc = db.documents.find_one({"_id": ObjectId(document_id)})
    if doc is None or doc.get("active_version") == version:
        return
    purge_version(db, get_services().vectors, doc["project_id"], document_id, version)
