from datetime import UTC, datetime

import pytest
from bson import ObjectId
from pymongo import AsyncMongoClient

from app.core.database import init_db
from app.core.models import DocumentOut
from app.ingest import state


@pytest.fixture
async def adb(sync_db, mongo_url):
    """Async handle on the same database as `sync_db`, with indexes, like the API sees it."""
    client = AsyncMongoClient(mongo_url)
    db = client[sync_db.name]
    await init_db(db)
    yield db
    await client.close()


async def test_upsert_creates_then_bumps_version(adb, sync_db):
    first = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "https://x.dev/a")
    second = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "https://x.dev/a")

    doc_id, version, created = first
    assert (version, created) == (1, True)
    assert second == (doc_id, 2, False)
    doc = sync_db.documents.find_one({"_id": ObjectId(doc_id)})
    assert doc["status"] == "queued"
    assert doc["active_version"] is None
    assert doc["progress"] == {"done": 0, "total": 0}
    assert sync_db.documents.count_documents({}) == 1


async def test_upsert_resets_a_failed_document(adb, sync_db):
    doc_id, _, _ = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")
    state.fail(sync_db, doc_id, 1, "http_404", "server answered 404")

    await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")

    doc = sync_db.documents.find_one({"_id": ObjectId(doc_id)})
    assert (doc["status"], doc["error"], doc["version"]) == ("queued", None, 2)


async def test_upsert_refuses_deleting_document(adb, sync_db):
    doc_id, _, _ = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")
    sync_db.documents.update_one({"_id": ObjectId(doc_id)}, {"$set": {"status": "deleting"}})

    with pytest.raises(state.DocumentBusy):
        await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")

    assert sync_db.documents.find_one({"_id": ObjectId(doc_id)})["version"] == 1


async def test_unique_uri_per_project(adb, sync_db):
    a = await state.upsert_document(adb, "p1", "upload", "upload:guide.pdf", "guide.pdf")
    b = await state.upsert_document(adb, "p2", "upload", "upload:guide.pdf", "guide.pdf")

    assert a[0] != b[0]
    assert sync_db.documents.count_documents({}) == 2


async def test_advance_ignores_superseded_version(adb, sync_db):
    doc_id, _, _ = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")
    await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")

    assert state.advance(sync_db, doc_id, 1, "parsing") is False
    assert state.advance(sync_db, doc_id, 2, "embedding", total=7) is True

    doc = sync_db.documents.find_one({"_id": ObjectId(doc_id)})
    assert doc["status"] == "embedding"
    assert doc["progress"] == {"done": 0, "total": 7}


async def test_set_progress(adb, sync_db):
    doc_id, _, _ = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")
    state.advance(sync_db, doc_id, 1, "embedding", total=10)

    assert state.set_progress(sync_db, doc_id, 1, 4) is True

    assert sync_db.documents.find_one({"_id": ObjectId(doc_id)})["progress"] == {
        "done": 4,
        "total": 10,
    }


async def test_commit_refused_while_deleting(adb, sync_db):
    doc_id, _, _ = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")
    sync_db.documents.update_one({"_id": ObjectId(doc_id)}, {"$set": {"status": "deleting"}})

    assert state.commit(sync_db, doc_id, 1, chunk_count=3, content_hash="h") is False
    assert state.fail(sync_db, doc_id, 1, "internal", "boom") is False

    doc = sync_db.documents.find_one({"_id": ObjectId(doc_id)})
    assert (doc["status"], doc["active_version"]) == ("deleting", None)


async def test_commit_sets_active_version(adb, sync_db):
    doc_id, _, _ = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")
    now = datetime.now(UTC).replace(tzinfo=None)
    before = now.replace(microsecond=now.microsecond // 1000 * 1000)  # Mongo keeps milliseconds

    assert state.commit(sync_db, doc_id, 1, chunk_count=3, content_hash="abc", size_bytes=42)

    doc = sync_db.documents.find_one({"_id": ObjectId(doc_id)})
    assert (doc["status"], doc["active_version"], doc["chunk_count"]) == ("ready", 1, 3)
    assert (doc["content_hash"], doc["bytes"]) == ("abc", 42)
    assert doc["status_changed_at"] >= before


async def test_mark_skipped_keeps_active_version(adb, sync_db):
    doc_id, _, _ = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")
    state.commit(sync_db, doc_id, 1, chunk_count=3, content_hash="abc")
    await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")

    assert state.mark_skipped(sync_db, doc_id, 2) is True

    doc = sync_db.documents.find_one({"_id": ObjectId(doc_id)})
    assert (doc["status"], doc["active_version"], doc["version"]) == ("ready", 1, 2)


async def test_fail_records_error(adb, sync_db):
    doc_id, _, _ = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")

    assert state.fail(sync_db, doc_id, 1, "empty_document", "no text found") is True

    doc = sync_db.documents.find_one({"_id": ObjectId(doc_id)})
    assert doc["status"] == "failed"
    assert doc["error"] == {"code": "empty_document", "message": "no text found"}


def test_document_out_maps_error_message():
    oid = ObjectId()
    out = DocumentOut.from_mongo(
        {
            "_id": oid,
            "project_id": "p1",
            "kind": "url",
            "uri": "https://x.dev/a",
            "filename": "https://x.dev/a",
            "title": "A page",
            "status": "failed",
            "progress": {"done": 2, "total": 5},
            "error": {"code": "http_404", "message": "server answered 404"},
            "chunk_count": 0,
            "created_at": datetime(2026, 11, 22, tzinfo=UTC),
        }
    )

    body = out.model_dump(mode="json")
    assert body["id"] == str(oid)
    assert body["url"] == "https://x.dev/a"
    assert body["error_message"] == "server answered 404"
    assert body["progress"] == {"done": 2, "total": 5}
    assert set(body) == {
        "id",
        "project_id",
        "filename",
        "url",
        "title",
        "status",
        "progress",
        "error_message",
        "chunk_count",
        "created_at",
    }


def test_document_out_for_upload_has_no_url():
    out = DocumentOut.from_mongo(
        {
            "_id": ObjectId(),
            "project_id": "p1",
            "kind": "upload",
            "uri": "upload:guide.pdf",
            "filename": "guide.pdf",
            "status": "queued",
            "created_at": datetime(2026, 11, 22, tzinfo=UTC),
        }
    )

    assert (out.url, out.error_message, out.progress) == (None, None, {"done": 0, "total": 0})


async def test_new_version_starts_with_no_crash_history(adb, sync_db):
    doc_id, _, _ = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")
    sync_db.documents.update_one(
        {"_id": ObjectId(doc_id)}, {"$set": {"in_flight": True, "crashes": 2}}
    )

    await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")

    doc = sync_db.documents.find_one({"_id": ObjectId(doc_id)})
    assert doc["crashes"] == 0
    assert "in_flight" not in doc


async def test_begin_run_counts_only_runs_that_never_ended(adb, sync_db):
    doc_id, _, _ = await state.upsert_document(adb, "p1", "url", "https://x.dev/a", "a")

    assert state.begin_run(sync_db, doc_id, 1) == 0
    state.end_run(sync_db, doc_id, 1)
    assert state.begin_run(sync_db, doc_id, 1) == 0  # the last run ended normally
    assert state.begin_run(sync_db, doc_id, 1) == 1  # that run was killed before ending
    assert state.begin_run(sync_db, doc_id, 1) == 2
