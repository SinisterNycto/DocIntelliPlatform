"""The Celery side of sources: the sync task, the due-sources beat task and source deletion."""

from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId

from app.core.config import settings
from app.ports import TransientError
from app.sources import sync
from app.sources.sync import Discovery, Planned
from app.tasks import ingestion, maintenance, sources
from tests.test_ingest_pipeline import _new_doc

PID = str(ObjectId())
URL = "https://docs.example.com/guide"


@pytest.fixture
def worker(sync_db, services, monkeypatch, tmp_path):
    """Run tasks eagerly against the test database, the fakes and a temp upload dir."""
    queued = type("Queued", (), {"ingest": [], "delete": [], "sync": []})
    monkeypatch.setattr(ingestion, "get_sync_db", lambda: sync_db)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(ingestion.ingest_document, "delay", lambda *a: queued.ingest.append(a))
    monkeypatch.setattr(maintenance.delete_document, "delay", lambda *a: queued.delete.append(a))
    monkeypatch.setattr(sources.sync_source, "delay", lambda *a: queued.sync.append(a))
    sync_db.projects.insert_one({"_id": ObjectId(PID), "user_id": "u", "name": "p"})
    queued.upload_dir = tmp_path
    return queued


def add_source(sync_db, type="url", schedule="off", status="idle", next_sync_at=None, run_id="r0"):
    now = datetime.now(UTC)
    return str(
        sync_db.sources.insert_one(
            {
                "project_id": PID,
                "user_id": "u",
                "type": type,
                "key": f"{type}:{ObjectId()}",
                "config": {"type": type, "url": URL},
                "sync": {
                    "schedule": schedule,
                    "status": status,
                    "run_id": run_id,
                    "started_at": now,
                    "last_synced_at": None,
                    "next_sync_at": next_sync_at,
                    "error": None,
                    "stats": {},
                },
                "created_at": now,
            }
        ).inserted_id
    )


def row(sync_db, source_id):
    return sync_db.sources.find_one({"_id": ObjectId(source_id)})


def test_sync_due_claims_only_due_sources(worker, sync_db):
    now = datetime.now(UTC)
    past, future = now - timedelta(hours=1), now + timedelta(hours=1)
    due = add_source(sync_db, schedule="daily", next_sync_at=past)
    due_failed = add_source(sync_db, schedule="weekly", status="failed", next_sync_at=past)
    off = add_source(sync_db, schedule="off", next_sync_at=past)
    later = add_source(sync_db, schedule="daily", next_sync_at=future)
    running = add_source(sync_db, schedule="daily", status="running", next_sync_at=past)
    queued = add_source(sync_db, schedule="daily", status="queued", next_sync_at=past)
    never = add_source(sync_db, schedule="daily", next_sync_at=None)

    result = sources.sync_due_sources.apply().get()

    assert result == 2
    assert {args[0] for args in worker.sync} == {due, due_failed}
    for source_id in (due, due_failed):
        claimed = row(sync_db, source_id)
        assert claimed["sync"]["status"] == "queued"
        assert (source_id, claimed["sync"]["run_id"]) in worker.sync
        assert claimed["sync"]["run_id"] != "r0"
    for source_id, status in [
        (off, "idle"),
        (later, "idle"),
        (running, "running"),
        (queued, "queued"),
        (never, "idle"),
    ]:
        assert row(sync_db, source_id)["sync"]["status"] == status
        assert row(sync_db, source_id)["sync"]["run_id"] == "r0"


def test_sync_due_twice_does_not_claim_twice(worker, sync_db):
    past = datetime.now(UTC) - timedelta(hours=1)
    add_source(sync_db, schedule="daily", next_sync_at=past)

    sources.sync_due_sources.apply()
    sources.sync_due_sources.apply()

    assert len(worker.sync) == 1


def test_sync_source_task_runs_a_url_source(worker, sync_db):
    source_id = add_source(sync_db, status="queued", run_id="r1")

    result = sources.sync_source.apply(args=(source_id, "r1"))

    assert result.successful()
    doc = sync_db.documents.find_one({"source_id": source_id})
    assert doc["uri"] == URL
    assert worker.ingest == [(str(doc["_id"]), 1)]
    assert row(sync_db, source_id)["sync"]["status"] == "idle"


def test_sync_source_task_deletes_vanished_documents_through_the_queue(
    worker, sync_db, monkeypatch
):
    monkeypatch.setitem(
        sync.DISCOVERERS,
        "fake",
        lambda config, services, max_items, source_id: Discovery(
            [Planned(uri="https://docs.example.com/a", filename="a", kind="url")], []
        ),
    )
    source_id = add_source(sync_db, type="fake", status="queued", run_id="r1")
    keep = _new_doc(sync_db, uri="https://docs.example.com/a", project_id=PID, source_id=source_id)
    gone = _new_doc(sync_db, uri="https://docs.example.com/b", project_id=PID, source_id=source_id)
    sync_db.documents.update_many({}, {"$set": {"status": "ready", "active_version": 1}})

    sources.sync_source.apply(args=(source_id, "r1"))

    assert worker.delete == [(gone,)]
    assert worker.ingest == [(keep, 2)]


def test_transient_error_retries_then_fails(worker, sync_db, monkeypatch):
    attempts = []

    def discover(config, services, max_items, source_id):
        attempts.append(source_id)
        raise TransientError("robots.txt unavailable")

    monkeypatch.setitem(sync.DISCOVERERS, "fake", discover)
    source_id = add_source(sync_db, type="fake", schedule="daily", status="queued", run_id="r1")

    sources.sync_source.apply(args=(source_id, "r1"))

    assert len(attempts) == 1 + sources.sync_source.max_retries == 4
    state = row(sync_db, source_id)["sync"]
    assert (state["status"], state["error"]["code"]) == ("failed", "transient")
    assert state["next_sync_at"] is not None


def test_transient_error_then_success(worker, sync_db, monkeypatch):
    attempts = []

    def discover(config, services, max_items, source_id):
        attempts.append(1)
        if len(attempts) == 1:
            raise TransientError("blip")
        return Discovery([Planned(uri=URL, filename=URL, kind="url")], [])

    monkeypatch.setitem(sync.DISCOVERERS, "fake", discover)
    source_id = add_source(sync_db, type="fake", status="queued", run_id="r1")

    sources.sync_source.apply(args=(source_id, "r1"))

    assert len(attempts) == 2
    assert row(sync_db, source_id)["sync"]["status"] == "idle"
    assert len(worker.ingest) == 1


def test_delete_source_documents_removes_only_that_sources_documents(worker, sync_db, services):
    from app.ports import VectorRecord

    source_id = add_source(sync_db)
    mine = _new_doc(sync_db, uri="git:s:a.md", kind="git", project_id=PID, source_id=source_id)
    theirs = _new_doc(sync_db, uri="https://x.dev/b", project_id=PID, source_id="another")
    loose = _new_doc(sync_db, uri="upload:c.md", kind="upload", project_id=PID)
    for doc_id in (mine, theirs):
        sync_db.chunks.insert_one(
            {"_id": f"{doc_id}:1:0", "project_id": PID, "document_id": doc_id, "version": 1}
        )
        services.vectors.upsert(PID, [VectorRecord(f"{doc_id}:1:0", [0.0] * 4, {})])
    (worker.upload_dir / f"{mine}-v1.md").write_text("# a")

    sources.delete_source_documents.apply(args=(source_id, PID))

    assert sync_db.documents.find_one({"_id": ObjectId(mine)}) is None
    assert sync_db.chunks.count_documents({"document_id": mine}) == 0
    assert not (worker.upload_dir / f"{mine}-v1.md").exists()
    assert set(services.vectors.namespaces[PID]) == {f"{theirs}:1:0"}
    assert sync_db.documents.find_one({"_id": ObjectId(theirs)}) is not None
    assert sync_db.chunks.count_documents({"document_id": theirs}) == 1
    assert sync_db.documents.find_one({"_id": ObjectId(loose)}) is not None


def test_one_failed_enqueue_does_not_stop_the_scheduler(worker, sync_db, monkeypatch):
    past = datetime.now(UTC) - timedelta(hours=1)
    ids = [add_source(sync_db, schedule="daily", next_sync_at=past) for _ in range(2)]
    queued = []

    def delay(source_id, run_id):
        if not queued and not refused:
            refused.append(source_id)
            raise ConnectionError("broker unreachable")
        queued.append(source_id)

    refused = []
    monkeypatch.setattr(sources.sync_source, "delay", delay)

    assert sources.sync_due_sources.apply().get() == 1

    assert sorted(refused + queued) == sorted(ids)
    state = row(sync_db, refused[0])["sync"]
    assert (state["status"], state["error"]["code"]) == ("failed", "enqueue_failed")
    assert row(sync_db, queued[0])["sync"]["status"] == "queued"


def test_error_after_discovery_ends_the_run_failed(worker, sync_db, monkeypatch):
    def refuse(*args):
        raise ConnectionError("broker unreachable")

    monkeypatch.setattr(ingestion.ingest_document, "delay", refuse)
    source_id = add_source(sync_db, schedule="daily", status="queued", run_id="r1")

    result = sources.sync_source.apply(args=(source_id, "r1"))

    assert isinstance(result.result, ConnectionError)
    state = row(sync_db, source_id)["sync"]
    assert (state["status"], state["error"]["code"]) == ("failed", "internal")
    assert state["next_sync_at"] is not None
