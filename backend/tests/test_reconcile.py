from datetime import UTC, datetime, timedelta

from bson import ObjectId

from app.ingest.reconcile import reconcile
from app.ports import VectorRecord
from tests.test_ingest_pipeline import _doc, _new_doc

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)
OLD = NOW - timedelta(minutes=45)
FRESH = NOW - timedelta(minutes=5)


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
