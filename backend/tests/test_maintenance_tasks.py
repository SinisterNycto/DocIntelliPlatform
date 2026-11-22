"""The maintenance tasks pass the upload directory, so deletion covers the uploaded PDF too."""

import pytest
from bson import ObjectId

from app.core.config import settings
from app.tasks import ingestion, maintenance
from tests.test_ingest_pipeline import _new_doc


@pytest.fixture
def worker(sync_db, services, monkeypatch, tmp_path):
    monkeypatch.setattr(ingestion, "get_sync_db", lambda: sync_db)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    return tmp_path


def test_delete_document_task_removes_the_upload(worker, sync_db):
    doc_id = _new_doc(sync_db, uri="upload:guide.pdf", kind="upload", status="deleting")
    (worker / f"{doc_id}-v1.pdf").write_bytes(b"%PDF-1.4\n")

    maintenance.delete_document.apply(args=(doc_id,))

    assert list(worker.iterdir()) == []


def test_delete_project_task_removes_the_uploads(worker, sync_db):
    pid = str(ObjectId())
    sync_db.projects.insert_one({"_id": ObjectId(pid), "user_id": "u", "status": "deleting"})
    doc_id = _new_doc(sync_db, uri="upload:guide.pdf", kind="upload", project_id=pid)
    (worker / f"{doc_id}-v1.pdf").write_bytes(b"%PDF-1.4\n")

    maintenance.delete_project.apply(args=(pid,))

    assert list(worker.iterdir()) == []
