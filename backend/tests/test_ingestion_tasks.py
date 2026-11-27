import pytest  # noqa: E402
from bson import ObjectId  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.ingest.pipeline import IngestOutcome  # noqa: E402
from app.ports import FetchResult  # noqa: E402
from app.tasks import ingestion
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


def _mark_crashed_run(sync_db, doc_id: str, crashes: int) -> None:
    """A previous delivery was killed mid-run (e.g. out of memory): its run marker is still set."""
    sync_db.documents.update_one(
        {"_id": ObjectId(doc_id)}, {"$set": {"in_flight": True, "crashes": crashes}}
    )


def test_clean_run_leaves_no_run_marker(worker, sync_db):
    doc_id = _new_doc(sync_db)

    ingestion.ingest_document.apply(args=(doc_id, 1))

    doc = _doc(sync_db, doc_id)
    assert doc["status"] == "ready"
    assert not doc.get("in_flight")
    assert doc.get("crashes", 0) == 0


def test_one_crashed_delivery_is_counted_then_retried(worker, sync_db):
    doc_id = _new_doc(sync_db)
    _mark_crashed_run(sync_db, doc_id, crashes=0)

    ingestion.ingest_document.apply(args=(doc_id, 1))

    doc = _doc(sync_db, doc_id)
    assert doc["status"] == "ready"
    assert doc["crashes"] == 1
    assert not doc.get("in_flight")


def test_repeated_worker_crashes_mark_failed_instead_of_looping(worker, sync_db, monkeypatch):
    doc_id = _new_doc(sync_db)
    _mark_crashed_run(sync_db, doc_id, crashes=settings.INGEST_MAX_ATTEMPTS - 1)
    calls = []
    monkeypatch.setattr(ingestion, "run_ingestion", lambda *a: calls.append(a))

    result = ingestion.ingest_document.apply(args=(doc_id, 1))

    doc = _doc(sync_db, doc_id)
    assert result.get() == "failed"
    assert doc["status"] == "failed"
    assert doc["error"]["code"] == "worker_crashed"
    assert not doc.get("in_flight")
    assert calls == []


def test_run_marker_cleared_when_a_transient_error_schedules_a_retry(
    worker, sync_db, services, monkeypatch
):
    doc_id = _new_doc(sync_db)
    seen = []

    def run_once_failing(db, *a):
        seen.append(db.documents.find_one({"_id": ObjectId(doc_id)}).get("in_flight"))
        if len(seen) == 1:
            raise ingestion.TransientError("blip")
        return IngestOutcome("ready", None)

    monkeypatch.setattr(ingestion, "run_ingestion", run_once_failing)

    ingestion.ingest_document.apply(args=(doc_id, 1))

    assert seen == [True, True]  # each run saw its own marker, not a crash
    assert _doc(sync_db, doc_id).get("crashes", 0) == 0


def test_markdown_upload_file_removed_when_skipped(worker, sync_db):
    doc_id = _new_doc(sync_db, uri="upload:guide.md", kind="upload", upload_ext="md")
    upload = worker.upload_dir / f"{doc_id}-v1.md"
    upload.write_bytes(PAGE)

    assert ingestion.ingest_document.apply(args=(doc_id, 1)).result == "ready"
    assert not upload.exists()

    version = _bump(sync_db, doc_id)
    again = worker.upload_dir / f"{doc_id}-v{version}.md"
    again.write_bytes(PAGE)  # identical content: the run is skipped

    assert ingestion.ingest_document.apply(args=(doc_id, version)).result == "skipped"
    assert not again.exists()
