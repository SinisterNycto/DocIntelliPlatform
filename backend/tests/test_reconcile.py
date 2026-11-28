from datetime import UTC, datetime, timedelta

from bson import ObjectId

from app.core.config import settings
from app.ingest.reconcile import reconcile
from app.ports import VectorRecord
from tests.test_ingest_pipeline import _doc, _new_doc

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)
OLD = NOW - timedelta(minutes=45)
FRESH = NOW - timedelta(minutes=5)
LOST = NOW - timedelta(hours=settings.INGEST_QUEUED_STUCK_HOURS, minutes=1)  # past a backlog


class Recorder:
    def __init__(self):
        self.calls = []

    def ingest(self, document_id, version):
        self.calls.append(("ingest", document_id, version))

    def delete_document(self, document_id):
        self.calls.append(("delete_document", document_id))

    def delete_project(self, project_id):
        self.calls.append(("delete_project", project_id))


def _project(sync_db, **extra) -> str:
    return str(sync_db.projects.insert_one({"user_id": "u", "name": "p", **extra}).inserted_id)


def test_reconcile_retries_stuck_and_fails_after_max(sync_db, services):
    pid = _project(sync_db)
    stuck = _new_doc(sync_db, project_id=pid, status="embedding", status_changed_at=OLD)
    worn = _new_doc(
        sync_db,
        uri="https://x.dev/b",
        project_id=pid,
        status="fetching",
        status_changed_at=OLD,
        attempts=3,
    )
    enqueue = Recorder()

    counts = reconcile(sync_db, services.vectors, NOW, enqueue)

    assert enqueue.calls == [("ingest", stuck, 1)]
    assert _doc(sync_db, stuck)["attempts"] == 1
    assert (_doc(sync_db, worn)["status"], _doc(sync_db, worn)["error"]["code"]) == (
        "failed",
        "stuck",
    )
    assert (counts["retried"], counts["failed"]) == (1, 1)


def test_reconcile_ignores_fresh_work(sync_db, services):
    pid = _project(sync_db)
    _new_doc(sync_db, project_id=pid, status="embedding", status_changed_at=FRESH)
    _new_doc(sync_db, uri="https://x.dev/b", project_id=pid, status="ready", status_changed_at=OLD)
    enqueue = Recorder()

    counts = reconcile(sync_db, services.vectors, NOW, enqueue)

    assert enqueue.calls == []
    assert counts["retried"] == counts["failed"] == 0


def test_reconcile_resumes_deleting(sync_db, services):
    pid = _project(sync_db)
    doc = _new_doc(sync_db, project_id=pid, status="deleting", status_changed_at=OLD)
    gone_project = _project(sync_db, status="deleting", deleting_since=OLD)
    _new_doc(
        sync_db,
        uri="https://x.dev/c",
        project_id=gone_project,
        status="deleting",
        status_changed_at=OLD,
    )
    enqueue = Recorder()

    counts = reconcile(sync_db, services.vectors, NOW, enqueue)

    # documents of a deleting project are left to the project deletion
    assert sorted(enqueue.calls) == [("delete_document", doc), ("delete_project", gone_project)]
    assert (counts["deleting_documents"], counts["deleting_projects"]) == (1, 1)


def test_reconcile_drops_orphan_namespaces(sync_db, services):
    live = _project(sync_db)
    orphan = str(ObjectId())
    record = VectorRecord("d:1:0", [1.0] * services.embedder.dim, {"document_id": "d"})
    for namespace in (live, orphan, "contract-test"):
        services.vectors.upsert(namespace, [record])

    counts = reconcile(sync_db, services.vectors, NOW, Recorder())

    assert sorted(services.vectors.list_namespaces()) == sorted([live, "contract-test"])
    assert counts["orphan_namespaces"] == 1


def test_reconcile_leaves_documents_waiting_in_the_queue(sync_db, services):
    """A long backlog is not a stuck run: queued time doesn't count against INGEST_STUCK_MINUTES."""
    pid = _project(sync_db)
    waiting = _new_doc(sync_db, project_id=pid, status="queued", status_changed_at=OLD)
    enqueue = Recorder()

    counts = reconcile(sync_db, services.vectors, NOW, enqueue)

    assert counts["retried"] == counts["failed"] == 0
    assert enqueue.calls == []
    assert _doc(sync_db, waiting).get("attempts", 0) == 0


def test_reconcile_requeues_a_document_whose_message_was_lost(sync_db, services):
    pid = _project(sync_db)
    lost = _new_doc(
        sync_db, project_id=pid, status="queued", status_changed_at=NOW - timedelta(hours=7)
    )
    enqueue = Recorder()

    counts = reconcile(sync_db, services.vectors, NOW, enqueue)

    assert counts["retried"] == 1
    assert enqueue.calls == [("ingest", lost, 1)]


def test_reconcile_giving_up_on_a_stuck_upload_removes_its_file(sync_db, services, tmp_path):
    pid = _project(sync_db)
    worn = _new_doc(
        sync_db,
        uri="upload:guide.pdf",
        kind="upload",
        project_id=pid,
        status="parsing",
        status_changed_at=OLD,
        attempts=3,
    )
    (tmp_path / f"{worn}-v1.pdf").write_bytes(b"%PDF-1.4\n")

    reconcile(sync_db, services.vectors, NOW, Recorder(), upload_dir=str(tmp_path))

    assert _doc(sync_db, worn)["status"] == "failed"
    assert list(tmp_path.iterdir()) == []


def _source(sync_db, project_id, status, started_at, schedule="off", **extra) -> str:
    return str(
        sync_db.sources.insert_one(
            {
                "project_id": project_id,
                "user_id": "u",
                "type": "url",
                "key": f"url:{ObjectId()}",
                "config": {"type": "url", "url": "https://x.dev/"},
                "sync": {
                    "schedule": schedule,
                    "status": status,
                    "run_id": "r1",
                    "started_at": started_at,
                    "last_synced_at": None,
                    "next_sync_at": None,
                    "error": None,
                    "stats": {},
                },
                **extra,
            }
        ).inserted_id
    )


def test_stuck_sync_marked_failed(sync_db, services):
    pid = _project(sync_db)
    stuck_queued = _source(sync_db, pid, "queued", LOST)
    stuck_running = _source(sync_db, pid, "running", OLD, schedule="daily")
    fresh = _source(sync_db, pid, "running", FRESH)
    waiting = _source(sync_db, pid, "queued", NOW - timedelta(minutes=31))  # a backlog
    idle = _source(sync_db, pid, "idle", OLD)
    failed = _source(sync_db, pid, "failed", OLD)

    counts = reconcile(sync_db, services.vectors, NOW, Recorder())

    def sync_of(source_id):
        return sync_db.sources.find_one({"_id": ObjectId(source_id)})["sync"]

    assert counts["stuck_sources"] == 2
    assert sync_of(waiting)["status"] == "queued"
    for source_id in (stuck_queued, stuck_running):
        assert sync_of(source_id)["status"] == "failed"
        assert sync_of(source_id)["error"]["code"] == "stuck"
    assert sync_of(stuck_queued)["next_sync_at"] is None
    assert sync_of(stuck_running)["next_sync_at"] == (NOW + timedelta(days=1)).replace(tzinfo=None)
    assert (sync_of(fresh)["status"], sync_of(idle)["status"], sync_of(failed)["status"]) == (
        "running",
        "idle",
        "failed",
    )


def test_orphan_source_documents_deleted(sync_db, services):
    pid = _project(sync_db)
    source_id = _source(sync_db, pid, "idle", FRESH)
    kept = _new_doc(sync_db, uri="https://x.dev/a", project_id=pid, source_id=source_id)
    plain = _new_doc(sync_db, uri="upload:b.md", kind="upload", project_id=pid)
    orphan = _new_doc(
        sync_db, uri="https://x.dev/c", project_id=pid, source_id=str(ObjectId()), status="ready"
    )
    malformed = _new_doc(sync_db, uri="https://x.dev/d", project_id=pid, source_id="not-an-id")
    already = _new_doc(
        sync_db,
        uri="https://x.dev/e",
        project_id=pid,
        source_id=str(ObjectId()),
        status="deleting",
        status_changed_at=FRESH,
    )
    enqueue = Recorder()

    counts = reconcile(sync_db, services.vectors, NOW, enqueue)

    assert counts["orphan_documents"] == 2
    assert sorted(enqueue.calls) == sorted(
        [("delete_document", orphan), ("delete_document", malformed)]
    )
    for doc_id in (orphan, malformed):
        assert _doc(sync_db, doc_id)["status"] == "deleting"
    assert _doc(sync_db, kept)["status"] == _doc(sync_db, plain)["status"] == "queued"
    assert _doc(sync_db, already)["status"] == "deleting"


def test_orphan_documents_of_a_deleting_project_are_left_to_the_project(sync_db, services):
    gone_project = _project(sync_db, status="deleting", deleting_since=FRESH)
    _new_doc(sync_db, uri="https://x.dev/a", project_id=gone_project, source_id=str(ObjectId()))
    enqueue = Recorder()

    counts = reconcile(sync_db, services.vectors, NOW, enqueue)

    assert counts["orphan_documents"] == 0 and enqueue.calls == []
