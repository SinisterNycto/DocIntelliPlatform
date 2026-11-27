import pytest
from bson import ObjectId

from app.ingest.deletion import delete_document_data, delete_project_data, remove_uploads
from app.ingest.pipeline import run_ingestion
from app.ports import FetchResult
from tests.test_ingest_pipeline import PAGE, PAGE_URL, _bump, _new_doc


def _ingest(sync_db, services, doc_id, version=1):
    assert run_ingestion(sync_db, services, doc_id, version, "/nonexistent").status == "ready"


@pytest.fixture
def page(services):
    services.fetcher.pages[PAGE_URL] = FetchResult(PAGE_URL, PAGE, "text/markdown")


def test_delete_document_removes_everything(sync_db, services, page):
    doc_id = _new_doc(sync_db)
    _ingest(sync_db, services, doc_id)
    services.fetcher.pages[PAGE_URL] = FetchResult(PAGE_URL, PAGE + b"\n\nv2", "text/markdown")
    _ingest(sync_db, services, doc_id, _bump(sync_db, doc_id))  # v1 left unpurged
    sync_db.documents.update_one({"_id": ObjectId(doc_id)}, {"$set": {"status": "deleting"}})

    delete_document_data(sync_db, services.vectors, doc_id)
    delete_document_data(sync_db, services.vectors, doc_id)  # repeat is harmless

    assert sync_db.documents.count_documents({}) == 0
    assert sync_db.chunks.count_documents({}) == 0
    assert services.vectors.list_ids("p1", "") == []


def test_delete_finds_vectors_without_chunk_rows(sync_db, services, page):
    doc_id = _new_doc(sync_db)
    _ingest(sync_db, services, doc_id)
    sync_db.chunks.delete_many({})  # e.g. a crash after upsert, before the chunk rows survived

    delete_document_data(sync_db, services.vectors, doc_id)

    assert services.vectors.list_ids("p1", "") == []


def test_delete_document_leaves_other_documents(sync_db, services, page):
    keep = _new_doc(sync_db, uri="https://docs.example.com/keep.md")
    services.fetcher.pages["https://docs.example.com/keep.md"] = FetchResult(
        "https://docs.example.com/keep.md", b"# Keep\n\nSomething else entirely.", "text/markdown"
    )
    _ingest(sync_db, services, keep)
    gone = _new_doc(sync_db)
    _ingest(sync_db, services, gone)

    delete_document_data(sync_db, services.vectors, gone)

    assert sync_db.chunks.distinct("document_id") == [keep]
    assert all(i.startswith(f"{keep}:") for i in services.vectors.list_ids("p1", ""))


def test_delete_project_removes_everything(sync_db, services, page):
    pid = str(ObjectId())
    sync_db.projects.insert_one({"_id": ObjectId(pid), "user_id": "u", "status": "deleting"})
    doc_id = _new_doc(sync_db, project_id=pid)
    _ingest(sync_db, services, doc_id)
    sync_db.messages.insert_one({"project_id": pid, "role": "user", "content": "hi"})
    sync_db.messages.insert_one({"project_id": "other", "role": "user", "content": "keep"})

    delete_project_data(sync_db, services.vectors, pid)

    assert sync_db.projects.count_documents({}) == 0
    assert sync_db.documents.count_documents({}) == 0
    assert sync_db.chunks.count_documents({}) == 0
    assert [m["content"] for m in sync_db.messages.find()] == ["keep"]
    assert pid not in services.vectors.list_namespaces()


def test_delete_project_removes_threads_traces_sources(sync_db, services):
    pid = str(ObjectId())
    sync_db.projects.insert_one({"_id": ObjectId(pid), "user_id": "u", "status": "deleting"})
    for coll in (sync_db.threads, sync_db.query_traces, sync_db.sources):
        coll.insert_one({"project_id": pid})
        coll.insert_one({"project_id": "other"})

    delete_project_data(sync_db, services.vectors, pid)

    for coll in (sync_db.threads, sync_db.query_traces, sync_db.sources):
        assert [d["project_id"] for d in coll.find()] == ["other"]


def _uploads(tmp_path, *doc_ids_and_versions):
    for doc_id, version in doc_ids_and_versions:
        (tmp_path / f"{doc_id}-v{version}.pdf").write_bytes(b"%PDF-1.4\n")


def test_delete_document_removes_its_uploaded_files(sync_db, services, tmp_path):
    doc_id = _new_doc(sync_db, uri="upload:guide.pdf", kind="upload")
    other = _new_doc(sync_db, uri="upload:other.pdf", kind="upload")
    _uploads(tmp_path, (doc_id, 1), (doc_id, 2), (other, 1))

    delete_document_data(sync_db, services.vectors, doc_id, upload_dir=str(tmp_path))

    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{other}-v1.pdf"]


def test_delete_project_removes_uploaded_files(sync_db, services, tmp_path):
    pid = str(ObjectId())
    sync_db.projects.insert_one({"_id": ObjectId(pid), "user_id": "u", "status": "deleting"})
    doc_id = _new_doc(sync_db, uri="upload:guide.pdf", kind="upload", project_id=pid)
    _uploads(tmp_path, (doc_id, 1))

    delete_project_data(sync_db, services.vectors, pid, upload_dir=str(tmp_path))

    assert list(tmp_path.iterdir()) == []


def test_remove_uploads_only_touches_known_extensions(tmp_path):
    for name in (
        "d1-v1.pdf",
        "d1-v2.md",
        "d1-v3.rst",
        "d1-v4.txt",
        "d1-v1.sh",
        "d1-v1",
        "d2-v1.md",
    ):
        (tmp_path / name).write_bytes(b"x")

    remove_uploads(str(tmp_path), "d1")

    assert sorted(p.name for p in tmp_path.iterdir()) == ["d1-v1", "d1-v1.sh", "d2-v1.md"]


def test_remove_uploads_of_one_version_leaves_the_others(tmp_path):
    for name in ("d1-v1.md", "d1-v2.md", "d1-v10.md", "d1-v2.sh"):
        (tmp_path / name).write_bytes(b"x")

    remove_uploads(str(tmp_path), "d1", version=2)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["d1-v1.md", "d1-v10.md", "d1-v2.sh"]


def test_remove_uploads_does_not_follow_a_symlink_out_of_the_directory(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_bytes(b"keep")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "d1-v1.md").symlink_to(outside)

    remove_uploads(str(uploads), "d1")

    assert outside.read_bytes() == b"keep"


def test_remove_uploads_in_a_missing_directory_is_harmless(tmp_path):
    remove_uploads(str(tmp_path / "nope"), "d1")
