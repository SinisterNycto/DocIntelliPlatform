"""Celery tasks for the maintenance queue: deletion and the hourly reconciler."""

import logging
from datetime import UTC, datetime

from app.core.config import settings
from app.ingest.deletion import delete_document_data, delete_project_data
from app.ingest.reconcile import reconcile as reconcile_once
from app.ports import TransientError
from app.tasks import ingestion
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

_RETRY = {"autoretry_for": (TransientError,), "retry_backoff": 10, "max_retries": 5}


@celery_app.task(**_RETRY)
def delete_document(document_id: str) -> None:
    delete_document_data(
        ingestion.get_sync_db(),
        ingestion.get_services().vectors,
        document_id,
        upload_dir=settings.UPLOAD_DIR,
    )


@celery_app.task(**_RETRY)
def delete_project(project_id: str) -> None:
    delete_project_data(
        ingestion.get_sync_db(),
        ingestion.get_services().vectors,
        project_id,
        upload_dir=settings.UPLOAD_DIR,
    )


class CeleryEnqueuer:
    def ingest(self, document_id: str, version: int) -> None:
        ingestion.ingest_document.delay(document_id, version)

    def delete_document(self, document_id: str) -> None:
        delete_document.delay(document_id)

    def delete_project(self, project_id: str) -> None:
        delete_project.delay(project_id)


@celery_app.task
def reconcile() -> dict:
    counts = reconcile_once(
        ingestion.get_sync_db(),
        ingestion.get_services().vectors,
        datetime.now(UTC),
        CeleryEnqueuer(),
        upload_dir=settings.UPLOAD_DIR,
    )
    logger.info("reconcile: %s", counts)
    return counts
