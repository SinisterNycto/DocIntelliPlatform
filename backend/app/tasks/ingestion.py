import logging
import os
from functools import cache

import fitz  # PyMuPDF
import pymongo
import requests
from bson import ObjectId

from app import container
from app.core.config import settings
from app.core.files import is_within
from app.core.net import assert_public_http_url
from app.ingest import state
from app.ingest.deletion import purge_version
from app.ingest.pipeline import run_ingestion, upload_path
from app.ports import TransientError
from app.rag import pipeline
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@cache
def get_sync_db():
    """Celery workers use the sync driver; the client is created on first use."""
    return pymongo.MongoClient(settings.MONGODB_URI)[settings.DATABASE_NAME]


def update_doc_status(doc_id: str, status: str, error_msg: str = None):
    update_data = {"status": status}
    if error_msg:
        update_data["error_message"] = error_msg
    get_sync_db().documents.update_one({"_id": ObjectId(doc_id)}, {"$set": update_data})


@celery_app.task
def process_website_task(doc_id: str, project_id: str, url: str):
    """Scrapes a URL via Jina Reader, extracts markdown text, and chunks it into Pinecone."""
    logger.info(f"Starting web ingestion for {url}")

    try:
        update_doc_status(doc_id, "processing")
        # Re-check at fetch time: DNS may have changed since the API accepted the URL.
        assert_public_http_url(url)

        jina_url = f"https://r.jina.ai/{url}"
        response = requests.get(jina_url, timeout=30)
        response.raise_for_status()

        text = response.text

        if len(text) < 50:
            raise ValueError("Extracted text is too short. Might be an invalid page.")

        num_chunks = pipeline.get_rag_pipeline().process_document(project_id, text, source=url)

        logger.info(f"Successfully processed {url} into {num_chunks} chunks.")
        update_doc_status(doc_id, "completed")

    except Exception as e:
        logger.error(f"Failed to process website {url}: {e}")
        update_doc_status(doc_id, "failed", str(e))


@celery_app.task
def process_pdf_task(doc_id: str, project_id: str, file_path: str, filename: str):
    """Extracts text from a saved PDF file and chunks it into Pinecone."""
    logger.info(f"Starting PDF ingestion for {filename}")

    # Only ever read (and later delete) files the API wrote into the upload directory.
    if not is_within(file_path, settings.UPLOAD_DIR):
        logger.error(f"Refusing to process {file_path}: outside {settings.UPLOAD_DIR}")
        update_doc_status(doc_id, "failed", "invalid upload path")
        return

    try:
        update_doc_status(doc_id, "processing")

        pages = []
        extracted = 0
        with fitz.open(file_path) as pdf:
            for page_number, page in enumerate(pdf, start=1):
                page_text = page.get_text() or ""
                if not page_text.strip():
                    continue
                extracted += len(page_text.strip())
                pages.append((page_number, page_text))

        if extracted < 50:
            raise ValueError("Could not extract meaningful text from PDF.")

        num_chunks = 0
        for page_number, page_text in pages:
            num_chunks += pipeline.get_rag_pipeline().process_document(
                project_id, page_text, source=filename, page=page_number
            )

        logger.info(f"Successfully processed PDF {filename} into {num_chunks} chunks.")
        update_doc_status(doc_id, "completed")

    except Exception as e:
        logger.error(f"Failed to process PDF {filename}: {e}")
        update_doc_status(doc_id, "failed", str(e))
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)


# --- v2 ---------------------------------------------------------------------------------------


def get_services():
    return container.get_services()


def _remove_upload(document_id: str, version: int) -> None:
    path = upload_path(settings.UPLOAD_DIR, document_id, version)
    if is_within(path, settings.UPLOAD_DIR):
        path.unlink(missing_ok=True)


@celery_app.task(bind=True, max_retries=settings.INGEST_MAX_ATTEMPTS)
def ingest_document(self, document_id: str, version: int) -> str:
    """Ingest one version of a document. Transient failures retry with exponential backoff."""
    db = get_sync_db()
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
