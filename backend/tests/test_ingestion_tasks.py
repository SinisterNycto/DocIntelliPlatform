from unittest.mock import MagicMock

from app.tasks import ingestion


def test_website_task_rechecks_url_before_fetching(monkeypatch):
    statuses = []
    monkeypatch.setattr(ingestion, "update_doc_status", lambda *a: statuses.append(a))
    fetch = MagicMock()
    monkeypatch.setattr(ingestion.requests, "get", fetch)

    ingestion.process_website_task.run("doc1", "proj1", "http://127.0.0.1:6379/")

    fetch.assert_not_called()
    assert statuses[-1][:2] == ("doc1", "failed")


# --- v2 tasks -------------------------------------------------------------------------------

import pytest  # noqa: E402
from bson import ObjectId  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.ports import FetchResult  # noqa: E402
from tests.test_ingest_pipeline import PAGE, PAGE_URL, _bump, _doc, _new_doc  # noqa: E402


@pytest.fixture
def worker(sync_db, services, monkeypatch, tmp_path):
    """Run tasks eagerly against the test database, the fakes and a temp upload dir."""
    purged = []
    monkeypatch.setattr(ingestion, "get_sync_db", lambda: sync_db)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(ingestion.purge_document_version, "delay", lambda *a: purged.append(a))
    services.fetcher.pages[PAGE_URL] = FetchResult(PAGE_URL, PAGE, "text/markdown")
    return type("Worker", (), {"purged": purged, "upload_dir": tmp_path})


def test_task_retries_transient_error_then_succeeds(worker, sync_db, services):
    doc_id = _new_doc(sync_db)
    services.vectors.fail_next_upserts = 1

    result = ingestion.ingest_document.apply(args=(doc_id, 1))

    assert _doc(sync_db, doc_id)["status"] == "ready"
    assert result.successful()


def test_transient_index_error_retries_then_fails(worker, sync_db, services, text_extract):
    doc_id = _new_doc(sync_db, uri="upload:guide.pdf", kind="upload")
    upload = worker.upload_dir / f"{doc_id}-v1.pdf"
    upload.write_bytes(b"%PDF-1.4 not really parsed")
    services.vectors.fail_next_upserts = 1

    ingestion.ingest_document.apply(args=(doc_id, 1), retries=settings.INGEST_MAX_ATTEMPTS)

    doc = _doc(sync_db, doc_id)
    assert (doc["status"], doc["error"]["code"]) == ("failed", "transient")
    assert not upload.exists()


@pytest.fixture
def text_extract(monkeypatch):
    """Uploads are PDFs; these tests aren't about docling, so extraction returns fixed text."""
    from app.ingest import pipeline
    from app.ingest.extract import ExtractedDoc, ExtractedPage

    monkeypatch.setattr(
        pipeline,
        "extract",
        lambda raw, content_type, uri: ExtractedDoc(
            None, [ExtractedPage(1, "The deploy freeze starts on Friday at noon.")]
        ),
    )


def test_unexpected_error_marks_failed_internal(worker, sync_db, services, monkeypatch):
    doc_id = _new_doc(sync_db)

    def explode(*args, **kwargs):
        raise RuntimeError("bug with secret details")

    monkeypatch.setattr(services.embedder, "embed_documents", explode)

    ingestion.ingest_document.apply(args=(doc_id, 1))

    doc = _doc(sync_db, doc_id)
    assert (doc["status"], doc["error"]["code"]) == ("failed", "internal")
    assert "secret" not in doc["error"]["message"]


def test_ready_reingest_enqueues_purge_of_previous_version(worker, sync_db, services):
    doc_id = _new_doc(sync_db)
    ingestion.ingest_document.apply(args=(doc_id, 1))
    changed = PAGE + b"\n\nChanged."
    services.fetcher.pages[PAGE_URL] = FetchResult(PAGE_URL, changed, "text/markdown")

    ingestion.ingest_document.apply(args=(doc_id, _bump(sync_db, doc_id)))

    assert worker.purged == [(doc_id, 1)]


def test_upload_file_removed_when_done(worker, sync_db, text_extract):
    doc_id = _new_doc(sync_db, uri="upload:guide.pdf", kind="upload")
    upload = worker.upload_dir / f"{doc_id}-v1.pdf"
    upload.write_bytes(b"%PDF-1.4")

    ingestion.ingest_document.apply(args=(doc_id, 1))

    assert _doc(sync_db, doc_id)["status"] == "ready"
    assert not upload.exists()


def test_purge_task_skips_the_active_version(worker, sync_db, services):
    doc_id = _new_doc(sync_db)
    ingestion.ingest_document.apply(args=(doc_id, 1))

    ingestion.purge_document_version.run(doc_id, 1)

    assert sync_db.chunks.count_documents({"document_id": doc_id}) > 0
    assert services.vectors.list_ids("p1", f"{doc_id}:1:")


def test_purge_task_removes_an_old_version(worker, sync_db, services):
    doc_id = _new_doc(sync_db)
    ingestion.ingest_document.apply(args=(doc_id, 1))
    sync_db.documents.update_one({"_id": ObjectId(doc_id)}, {"$set": {"active_version": 2}})

    ingestion.purge_document_version.run(doc_id, 1)

    assert sync_db.chunks.count_documents({"document_id": doc_id}) == 0
    assert services.vectors.list_ids("p1", f"{doc_id}:") == []


def test_purge_task_ignores_deleted_documents(worker, sync_db):
    ingestion.purge_document_version.run(str(ObjectId()), 1)  # no error
