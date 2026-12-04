"""One sync run of a source against real MongoDB (sync driver) and the fakes."""

from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId

from app.core.config import settings
from app.ingest.extract import extract, text_hash
from app.ports import TransientError
from app.sources import sync
from app.sources.sync import Discovery, Planned, SyncError, claim, run_sync

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
PID = str(ObjectId())
URL = "https://docs.example.com/guide"


class Recorder:
    """The `SyncEnqueuer`; `on_ingest` lets a test act while the run is in progress."""

    def __init__(self, on_ingest=None):
        self.calls = []
        self.on_ingest = on_ingest

    def ingest(self, document_id, version):
        self.calls.append(("ingest", document_id, version))
        if self.on_ingest:
            self.on_ingest(len(self.calls))

    def delete_document(self, document_id):
        self.calls.append(("delete_document", document_id))

    def kinds(self, name):
        return [c for c in self.calls if c[0] == name]


@pytest.fixture(autouse=True)
def project(sync_db):
    sync_db.projects.insert_one({"_id": ObjectId(PID), "user_id": "u", "name": "p"})


@pytest.fixture
def discovered(monkeypatch):
    """Register a `fake` source type whose discovery is whatever the test puts in `result`."""
    state = type("State", (), {"result": Discovery([], []), "calls": []})

    def discover(config, services, max_items, source_id):
        state.calls.append((config, max_items, source_id))
        if isinstance(state.result, Exception):
            raise state.result
        return state.result

    monkeypatch.setitem(sync.DISCOVERERS, "fake", discover)
    return state


def make_source(sync_db, type="fake", schedule="off", config=None, run_id="r1", **sync_fields):
    row = {
        "project_id": PID,
        "user_id": "u",
        "type": type,
        "key": f"{type}:{ObjectId()}",
        "config": config or {"type": type, "url": URL},
        "sync": {
            "schedule": schedule,
            "status": "queued",
            "run_id": run_id,
            "started_at": NOW - timedelta(minutes=1),
            "last_synced_at": None,
            "next_sync_at": None,
            "error": None,
            "stats": {},
            **sync_fields,
        },
        "created_at": NOW,
    }
    return str(sync_db.sources.insert_one(row).inserted_id)


def source(sync_db, source_id):
    return sync_db.sources.find_one({"_id": ObjectId(source_id)})


def items(*names, kind="url"):
    return [Planned(uri=f"https://docs.example.com/{n}", filename=n, kind=kind) for n in names]


def sync_once(sync_db, services, source_id, tmp_path, enqueue=None, run_id="r1", now=NOW):
    enqueue = enqueue or Recorder()
    stats = run_sync(sync_db, services, source_id, run_id, now, enqueue, str(tmp_path))
    return stats, enqueue


def docs_of(sync_db, source_id):
    return {d["uri"]: d for d in sync_db.documents.find({"source_id": source_id})}


def add_doc(sync_db, source_id, uri, status="ready", project_id=PID, **extra):
    row = {
        "project_id": project_id,
        "kind": "url",
        "uri": uri,
        "filename": uri,
        "version": 1,
        "active_version": 1,
        "status": status,
        "source_id": source_id,
        "created_at": NOW,
        "status_changed_at": NOW,
        **extra,
    }
    return str(sync_db.documents.insert_one(row).inserted_id)


def test_claim_is_conditional(sync_db):
    idle = make_source(sync_db, status="idle")
    running = make_source(sync_db, status="running")

    run_id = claim(sync_db, idle, NOW)

    assert run_id and claim(sync_db, idle, NOW) is None  # already queued
    assert claim(sync_db, running, NOW) is None
    row = source(sync_db, idle)
    assert (row["sync"]["status"], row["sync"]["run_id"], row["sync"]["started_at"]) == (
        "queued",
        run_id,
        NOW.replace(tzinfo=None),
    )
    assert claim(sync_db, str(ObjectId()), NOW) is None


def test_url_source_creates_document_with_source_id(sync_db, services, tmp_path):
    source_id = make_source(sync_db, type="url", config={"type": "url", "url": URL})

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    doc = sync_db.documents.find_one({"project_id": PID})
    assert (doc["kind"], doc["uri"], doc["filename"], doc["status"]) == (
        "url",
        URL,
        URL,
        "queued",
    )
    assert doc["source_id"] == source_id
    assert enqueue.calls == [("ingest", str(doc["_id"]), 1)]
    assert (stats.found, stats.queued, stats.removed, stats.failed) == (1, 1, 0, 0)
    row = source(sync_db, source_id)
    assert row["sync"]["status"] == "idle" and row["sync"]["error"] is None
    assert row["sync"]["last_synced_at"] == NOW.replace(tzinfo=None)
    assert row["sync"]["next_sync_at"] is None  # schedule off
    assert row["sync"]["stats"] == {
        "found": 1,
        "queued": 1,
        "unchanged": 0,
        "removed": 0,
        "skipped_quota": 0,
        "failed": 0,
    }


def test_resync_bumps_the_url_document_and_schedules_the_next_run(sync_db, services, tmp_path):
    source_id = make_source(sync_db, type="url", schedule="daily")
    sync_once(sync_db, services, source_id, tmp_path)
    sync_db.sources.update_one({"_id": ObjectId(source_id)}, {"$set": {"sync.status": "queued"}})

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    doc = sync_db.documents.find_one({"project_id": PID})
    assert doc["version"] == 2 and enqueue.calls == [("ingest", str(doc["_id"]), 2)]
    assert sync_db.documents.count_documents({}) == 1
    assert source(sync_db, source_id)["sync"]["next_sync_at"] == (NOW + timedelta(days=1)).replace(
        tzinfo=None
    )


@pytest.mark.parametrize(
    ("schedule", "delta"), [("daily", timedelta(days=1)), ("weekly", timedelta(days=7))]
)
def test_next_sync_follows_the_schedule(sync_db, services, tmp_path, discovered, schedule, delta):
    discovered.result = Discovery(items("a"), [])
    source_id = make_source(sync_db, schedule=schedule)

    sync_once(sync_db, services, source_id, tmp_path)

    assert source(sync_db, source_id)["sync"]["next_sync_at"] == (NOW + delta).replace(tzinfo=None)


def test_stale_run_id_does_nothing(sync_db, services, tmp_path, discovered):
    discovered.result = Discovery(items("a"), [])
    source_id = make_source(sync_db, run_id="current")

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path, run_id="old")

    assert enqueue.calls == [] and discovered.calls == []
    assert sync_db.documents.count_documents({}) == 0
    assert (stats.found, stats.queued) == (0, 0)
    row = source(sync_db, source_id)
    assert (row["sync"]["status"], row["sync"]["run_id"]) == ("queued", "current")


def test_run_for_a_failed_or_finished_source_does_nothing(sync_db, services, tmp_path, discovered):
    discovered.result = Discovery(items("a"), [])
    failed = make_source(sync_db, status="failed")
    idle = make_source(sync_db, status="idle")

    for source_id in (failed, idle):
        _, enqueue = sync_once(sync_db, services, source_id, tmp_path)
        assert enqueue.calls == []
    assert discovered.calls == []


def test_a_retry_of_the_same_run_continues(sync_db, services, tmp_path, discovered):
    discovered.result = Discovery(items("a"), [])
    source_id = make_source(sync_db, status="running")  # the first attempt died after starting

    _, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    assert len(enqueue.kinds("ingest")) == 1
    assert source(sync_db, source_id)["sync"]["status"] == "idle"


def test_discoverer_gets_the_config_the_cap_and_the_source_id(
    sync_db, services, tmp_path, discovered, monkeypatch
):
    monkeypatch.setattr(settings, "SOURCE_MAX_DOCUMENTS", 40)
    discovered.result = Discovery([], [])
    capped = make_source(sync_db, config={"type": "fake", "url": URL, "max_pages": 1000})
    smaller = make_source(sync_db, config={"type": "fake", "url": URL, "max_files": 7})
    plain = make_source(sync_db, config={"type": "fake", "url": URL})

    for source_id in (capped, smaller, plain):
        sync_once(sync_db, services, source_id, tmp_path)

    assert [(c[1], c[2]) for c in discovered.calls] == [(40, capped), (7, smaller), (40, plain)]
    assert discovered.calls[0][0]["url"] == URL


def test_quota_skips_new_but_resyncs_existing(sync_db, services, tmp_path, discovered, monkeypatch):
    monkeypatch.setattr(settings, "MAX_DOCUMENTS_PER_PROJECT", 2)
    source_id = make_source(sync_db)
    known = add_doc(sync_db, source_id, "https://docs.example.com/a")
    discovered.result = Discovery(items("a", "b", "c"), [])

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    assert sync_db.documents.count_documents({"project_id": PID}) == 2  # a, and one new: b
    assert (stats.found, stats.queued, stats.skipped_quota) == (3, 2, 1)
    assert set(docs_of(sync_db, source_id)) == {
        "https://docs.example.com/a",
        "https://docs.example.com/b",
    }
    assert sync_db.documents.find_one({"_id": ObjectId(known)})["version"] == 2
    assert len(enqueue.kinds("ingest")) == 2
    assert source(sync_db, source_id)["sync"]["status"] == "idle"


def test_hosted_allowance_is_a_ceiling_across_sources_and_projects(
    sync_db, services, tmp_path, discovered, monkeypatch
):
    monkeypatch.setattr(settings, "HOSTED_MODE", True)
    monkeypatch.setattr(settings, "HOSTED_MAX_DOCUMENTS_PER_USER", 3)
    elsewhere = ObjectId()  # the same person's project in an organization
    sync_db.projects.insert_one({"_id": elsewhere, "user_id": "u", "org_id": "o", "name": "q"})
    add_doc(sync_db, None, "upload:a.md", project_id=str(elsewhere))
    first, second = make_source(sync_db), make_source(sync_db)  # both created at 1 used

    discovered.result = Discovery(items("a", "b"), [])
    one, _ = sync_once(sync_db, services, first, tmp_path)
    discovered.result = Discovery(items("c", "d"), [])
    two, enqueue = sync_once(sync_db, services, second, tmp_path)

    assert sync_db.documents.count_documents({}) == 3
    assert (one.queued, one.skipped_quota) == (2, 0)
    assert (two.queued, two.skipped_quota) == (0, 2) and enqueue.calls == []
    assert source(sync_db, second)["sync"]["status"] == "idle"
    assert source(sync_db, second)["sync"]["error"] is None


def test_hosted_allowance_still_resyncs_known_documents(
    sync_db, services, tmp_path, discovered, monkeypatch
):
    monkeypatch.setattr(settings, "HOSTED_MODE", True)
    monkeypatch.setattr(settings, "HOSTED_MAX_DOCUMENTS_PER_USER", 1)
    source_id = make_source(sync_db)
    known = add_doc(sync_db, source_id, "https://docs.example.com/a")
    discovered.result = Discovery(items("a", "b"), [])

    stats, _ = sync_once(sync_db, services, source_id, tmp_path)

    assert (stats.queued, stats.skipped_quota) == (1, 1)
    assert sync_db.documents.find_one({"_id": ObjectId(known)})["version"] == 2
    assert set(docs_of(sync_db, source_id)) == {"https://docs.example.com/a"}


def test_no_hosted_allowance_without_hosted_mode(
    sync_db, services, tmp_path, discovered, monkeypatch
):
    monkeypatch.setattr(settings, "HOSTED_MAX_DOCUMENTS_PER_USER", 1)
    source_id = make_source(sync_db)
    discovered.result = Discovery(items("a", "b"), [])

    stats, _ = sync_once(sync_db, services, source_id, tmp_path)

    assert (stats.queued, stats.skipped_quota) == (2, 0)


def test_quota_counts_documents_of_other_sources_and_uploads(
    sync_db, services, tmp_path, discovered, monkeypatch
):
    monkeypatch.setattr(settings, "MAX_DOCUMENTS_PER_PROJECT", 2)
    add_doc(sync_db, None, "upload:a.md")
    add_doc(sync_db, "elsewhere", "https://docs.example.com/z")
    source_id = make_source(sync_db)
    discovered.result = Discovery(items("a"), [])

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    assert (stats.skipped_quota, stats.queued) == (1, 0) and enqueue.calls == []


def test_sync_adopts_an_existing_document_with_the_same_uri(
    sync_db, services, tmp_path, discovered, monkeypatch
):
    monkeypatch.setattr(settings, "MAX_DOCUMENTS_PER_PROJECT", 1)
    older = add_doc(sync_db, None, "https://docs.example.com/a")
    source_id = make_source(sync_db)
    discovered.result = Discovery(items("a"), [])

    stats, _ = sync_once(sync_db, services, source_id, tmp_path)

    assert stats.queued == 1 and stats.skipped_quota == 0
    assert sync_db.documents.find_one({"_id": ObjectId(older)})["source_id"] == source_id


def test_vanished_documents_removed(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db)
    keep_a = add_doc(sync_db, source_id, "https://docs.example.com/a")
    keep_b = add_doc(sync_db, source_id, "https://docs.example.com/b")
    keep_c = add_doc(sync_db, source_id, "https://docs.example.com/c")
    gone = add_doc(sync_db, source_id, "https://docs.example.com/d")
    already = add_doc(sync_db, source_id, "https://docs.example.com/e", status="deleting")
    other = add_doc(sync_db, "other-source", "https://docs.example.com/x")
    upload = add_doc(sync_db, None, "upload:y.md")
    discovered.result = Discovery(items("a", "b", "c"), [])

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    status = {
        d: sync_db.documents.find_one({"_id": ObjectId(d)})["status"]
        for d in (keep_a, keep_b, keep_c, gone, already, other, upload)
    }
    assert status[gone] == "deleting"
    assert [status[d] for d in (keep_a, keep_b, keep_c)] == ["queued"] * 3
    assert status[other] == status[upload] == "ready"
    assert enqueue.kinds("delete_document") == [("delete_document", gone)]
    assert stats.removed == 1
    row = source(sync_db, source_id)
    assert row["sync"]["error"] is None and row["sync"]["status"] == "idle"


@pytest.mark.parametrize(
    ("result", "reason"),
    [
        (Discovery(items("a"), ["robots.txt could not be read"]), "errors"),
        (Discovery([], []), "nothing"),
    ],
    ids=["discovery-errors", "found-nothing"],
)
def test_no_removal_when_discovery_failed_or_empty(
    sync_db, services, tmp_path, discovered, result, reason
):
    source_id = make_source(sync_db)
    old = [add_doc(sync_db, source_id, f"https://docs.example.com/old{n}") for n in range(4)]
    discovered.result = result

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    assert enqueue.kinds("delete_document") == []
    assert all(sync_db.documents.find_one({"_id": ObjectId(d)})["status"] == "ready" for d in old)
    assert stats.removed == 0
    row = source(sync_db, source_id)
    assert row["sync"]["status"] == "idle"
    assert row["sync"]["error"]["code"] == "removal_skipped"
    assert row["sync"]["error"]["message"]


def test_no_removal_above_half(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db)
    for n in range(4):
        add_doc(sync_db, source_id, f"https://docs.example.com/p{n}")
    discovered.result = Discovery(items("p0"), [])  # 3 of 4 would go

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    assert enqueue.kinds("delete_document") == [] and stats.removed == 0
    assert sync_db.documents.count_documents({"status": "deleting"}) == 0
    assert source(sync_db, source_id)["sync"]["error"]["code"] == "removal_skipped"


def test_removing_exactly_half_is_allowed(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db)
    for n in range(4):
        add_doc(sync_db, source_id, f"https://docs.example.com/p{n}")
    discovered.result = Discovery(items("p0", "p1"), [])

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    assert stats.removed == 2 and len(enqueue.kinds("delete_document")) == 2
    assert source(sync_db, source_id)["sync"]["error"] is None


def test_clean_sync_clears_a_previous_error(sync_db, services, tmp_path, discovered):
    discovered.result = Discovery(items("a"), [])
    source_id = make_source(sync_db, error={"code": "old", "message": "old"})

    sync_once(sync_db, services, source_id, tmp_path)

    assert source(sync_db, source_id)["sync"]["error"] is None


def test_source_deleted_mid_sync_stops(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db)
    discovered.result = Discovery(items(*[f"p{n}" for n in range(45)]), [])
    recorder = Recorder(
        on_ingest=lambda n: (
            sync_db.sources.delete_one({"_id": ObjectId(source_id)}) if n == 3 else None
        )
    )

    stats, _ = sync_once(sync_db, services, source_id, tmp_path, enqueue=recorder)

    created = list(sync_db.documents.find({"source_id": source_id}))
    assert 3 <= len(created) <= 20  # the row is re-checked every 20 items
    assert {d["status"] for d in created} == {"deleting"}
    assert len(recorder.kinds("delete_document")) == len(created)
    assert source(sync_db, source_id) is None  # never resurrected by the final write


def test_source_deleted_after_the_last_item_leaves_no_live_documents(
    sync_db, services, tmp_path, discovered
):
    source_id = make_source(sync_db)
    discovered.result = Discovery(items("a", "b"), [])
    recorder = Recorder(
        on_ingest=lambda n: (
            sync_db.sources.delete_one({"_id": ObjectId(source_id)}) if n == 2 else None
        )
    )

    sync_once(sync_db, services, source_id, tmp_path, enqueue=recorder)

    assert {d["status"] for d in sync_db.documents.find({"source_id": source_id})} == {"deleting"}
    assert source(sync_db, source_id) is None


def test_a_newer_run_is_not_overwritten(sync_db, services, tmp_path, discovered):
    discovered.result = Discovery(items("a"), [])
    source_id = make_source(sync_db)
    recorder = Recorder(
        on_ingest=lambda n: sync_db.sources.update_one(
            {"_id": ObjectId(source_id)},
            {"$set": {"sync.run_id": "r2", "sync.status": "queued"}},
        )
    )

    sync_once(sync_db, services, source_id, tmp_path, enqueue=recorder)

    row = source(sync_db, source_id)
    assert (row["sync"]["run_id"], row["sync"]["status"]) == ("r2", "queued")
    assert row["sync"]["last_synced_at"] is None


def test_sync_error_marks_failed_with_next_sync(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db, schedule="weekly")
    old = add_doc(sync_db, source_id, "https://docs.example.com/a")
    discovered.result = SyncError("repository_not_found", "public repository or ref not found")

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    row = source(sync_db, source_id)
    assert row["sync"]["status"] == "failed"
    assert row["sync"]["error"] == {
        "code": "repository_not_found",
        "message": "public repository or ref not found",
    }
    assert row["sync"]["next_sync_at"] == (NOW + timedelta(days=7)).replace(tzinfo=None)
    assert enqueue.calls == []
    assert sync_db.documents.find_one({"_id": ObjectId(old)})["status"] == "ready"
    assert stats.queued == 0


def test_sync_error_with_schedule_off_has_no_next_sync(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db, schedule="off")
    discovered.result = SyncError("boom", "it broke")

    sync_once(sync_db, services, source_id, tmp_path)

    row = source(sync_db, source_id)
    assert row["sync"]["status"] == "failed" and row["sync"]["next_sync_at"] is None


def test_unexpected_discovery_error_is_failed_internal(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db, schedule="daily")
    discovered.result = RuntimeError("bug with secret details")

    sync_once(sync_db, services, source_id, tmp_path)

    row = source(sync_db, source_id)
    assert (row["sync"]["status"], row["sync"]["error"]["code"]) == ("failed", "internal")
    assert "secret" not in row["sync"]["error"]["message"]
    assert row["sync"]["next_sync_at"] is not None


def test_transient_discovery_error_propagates_and_keeps_the_run(
    sync_db, services, tmp_path, discovered
):
    source_id = make_source(sync_db)
    discovered.result = TransientError("robots.txt unavailable")

    with pytest.raises(TransientError):
        sync_once(sync_db, services, source_id, tmp_path)

    assert source(sync_db, source_id)["sync"]["status"] == "running"


def test_mark_failed_only_for_its_own_run(sync_db):
    source_id = make_source(sync_db, schedule="daily", status="running")

    assert not sync.mark_failed(sync_db, source_id, "old", "transient", "m", NOW)
    assert sync.mark_failed(sync_db, source_id, "r1", "transient", "m", NOW)

    row = source(sync_db, source_id)
    assert (row["sync"]["status"], row["sync"]["error"]["code"]) == ("failed", "transient")
    assert row["sync"]["next_sync_at"] == (NOW + timedelta(days=1)).replace(tzinfo=None)


def test_document_being_deleted_counts_as_failed(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db)
    add_doc(sync_db, source_id, "https://docs.example.com/a", status="deleting")
    discovered.result = Discovery(items("a", "b"), [])

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    assert (stats.found, stats.queued, stats.failed) == (2, 1, 1)
    assert len(enqueue.kinds("ingest")) == 1
    assert source(sync_db, source_id)["sync"]["status"] == "idle"


def test_project_indexed_with_another_embedder_fails_the_run(
    sync_db, services, tmp_path, discovered
):
    sync_db.projects.update_one({"_id": ObjectId(PID)}, {"$set": {"embedder_id": "other/model"}})
    discovered.result = Discovery(items("a"), [])
    source_id = make_source(sync_db)

    _, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    row = source(sync_db, source_id)
    assert (row["sync"]["status"], row["sync"]["error"]["code"]) == ("failed", "embedder_mismatch")
    assert enqueue.calls == [] and discovered.calls == []


def test_deleting_project_stops_the_run(sync_db, services, tmp_path, discovered):
    sync_db.projects.update_one({"_id": ObjectId(PID)}, {"$set": {"status": "deleting"}})
    discovered.result = Discovery(items("a"), [])
    source_id = make_source(sync_db)

    _, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    assert enqueue.calls == [] and sync_db.documents.count_documents({}) == 0


# Git items arrive with their content: stored as `{id}-v{n}.{ext}`, skipped when text is the same.


def git_item(path, text, ext="md"):
    return Planned(
        uri=f"git:SRC:{path}",
        filename=f"o/r/{path}",
        kind="git",
        display_url=f"https://github.com/o/r/blob/main/{path}",
        content=text.encode(),
        upload_ext=ext,
    )


def test_git_items_are_stored_and_enqueued(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db, type="fake")
    discovered.result = Discovery(
        [git_item("docs/a.md", "# A\n\nalpha"), git_item("docs/b.rst", "B\n=\n\nbeta", "rst")], []
    )

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    docs = docs_of(sync_db, source_id)
    a = docs["git:SRC:docs/a.md"]
    assert (a["kind"], a["filename"], a["upload_ext"]) == ("git", "o/r/docs/a.md", "md")
    assert a["display_url"] == "https://github.com/o/r/blob/main/docs/a.md"
    assert (tmp_path / f"{a['_id']}-v1.md").read_bytes() == b"# A\n\nalpha"
    assert (
        tmp_path / f"{docs['git:SRC:docs/b.rst']['_id']}-v1.rst"
    ).read_bytes() == b"B\n=\n\nbeta"
    assert len(enqueue.kinds("ingest")) == 2 and stats.queued == 2


def test_git_item_with_the_same_text_is_unchanged(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db)
    text = "# A\n\nalpha\n"
    same = add_doc(
        sync_db,
        source_id,
        "git:SRC:a.md",
        kind="git",
        upload_ext="md",
        content_hash=text_hash(extract(text.encode(), "text/markdown", "a.md")),
    )
    edited = add_doc(
        sync_db,
        source_id,
        "git:SRC:b.md",
        kind="git",
        upload_ext="md",
        content_hash=text_hash(extract(b"# B\n\nold", "text/markdown", "b.md")),
    )
    working = add_doc(
        sync_db,
        source_id,
        "git:SRC:c.md",
        status="failed",
        kind="git",
        upload_ext="md",
        content_hash=text_hash(extract(b"# C\n\nsame", "text/markdown", "c.md")),
    )
    # trailing whitespace is not an edit (D28)
    discovered.result = Discovery(
        [
            git_item("a.md", "# A  \n\n\n\nalpha\n\n"),
            git_item("b.md", "# B\n\nnew"),
            git_item("c.md", "# C\n\nsame"),
        ],
        [],
    )

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    def version(doc_id):
        return sync_db.documents.find_one({"_id": ObjectId(doc_id)})["version"]

    assert (version(same), version(edited), version(working)) == (1, 2, 2)
    assert enqueue.kinds("ingest") == [("ingest", edited, 2), ("ingest", working, 2)]
    assert (stats.found, stats.unchanged, stats.queued) == (3, 1, 2)
    assert {p.name for p in tmp_path.iterdir()} == {f"{edited}-v2.md", f"{working}-v2.md"}


def test_unchanged_document_is_not_removed(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db)
    text = "# A\n\nalpha"
    add_doc(
        sync_db,
        source_id,
        "git:SRC:a.md",
        kind="git",
        upload_ext="md",
        content_hash=text_hash(extract(text.encode(), "text/markdown", "a.md")),
    )
    discovered.result = Discovery([git_item("a.md", text)], [])

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    assert enqueue.calls == [] and stats.unchanged == 1 and stats.removed == 0
    assert sync_db.documents.count_documents({"status": "deleting"}) == 0


def test_unwritable_upload_dir_fails_the_item(sync_db, services, tmp_path, discovered):
    source_id = make_source(sync_db)
    blocked = tmp_path / "file"
    blocked.write_text("not a directory")
    discovered.result = Discovery([git_item("a.md", "# A\n\nalpha")], [])

    rec = Recorder()
    stats = run_sync(sync_db, services, source_id, "r1", NOW, rec, str(blocked / "uploads"))

    doc = sync_db.documents.find_one({"source_id": source_id})
    assert (doc["status"], doc["error"]["code"]) == ("failed", "internal")
    assert rec.calls == [] and stats.failed == 1


# --- sitemap sources, through the real discoverer and the fake fetcher ---

SITE = "https://docs.example.com"


def sitemap_xml(*paths: str) -> bytes:
    body = "".join(f"<url><loc>{SITE}{p}</loc></url>" for p in paths)
    return f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'.encode()


def serve_site(services, *paths: str):
    from app.ports import FetchError, FetchResult

    services.fetcher.pages = {
        f"{SITE}/robots.txt": FetchError("http_404", "server answered 404"),
        f"{SITE}/sitemap.xml": FetchResult(f"{SITE}/sitemap.xml", sitemap_xml(*paths), "text/xml"),
    }


def sitemap_source(sync_db, **sync_fields):
    config = {"type": "sitemap", "url": f"{SITE}/sitemap.xml", "max_pages": 50, "path_prefix": None}
    return make_source(sync_db, type="sitemap", schedule="weekly", config=config, **sync_fields)


def test_sitemap_source_end_to_end(sync_db, services, tmp_path):
    serve_site(services, "/a", "/b", "/c")
    source_id = sitemap_source(sync_db)

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    docs = docs_of(sync_db, source_id)
    assert sorted(docs) == [f"{SITE}/a", f"{SITE}/b", f"{SITE}/c"]
    assert {d["crawl_delay_s"] for d in docs.values()} == {settings.CRAWL_DELAY_S}
    assert {d["kind"] for d in docs.values()} == {"url"}
    assert len(enqueue.kinds("ingest")) == 3
    assert (stats.found, stats.queued, stats.removed) == (3, 3, 0)
    assert source(sync_db, source_id)["sync"]["status"] == "idle"

    # a second sync, with one page gone from the sitemap, removes just that document
    sync_db.sources.update_one({"_id": ObjectId(source_id)}, {"$set": {"sync.status": "queued"}})
    serve_site(services, "/a", "/b")

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    assert stats.removed == 1 and len(enqueue.kinds("delete_document")) == 1
    docs = docs_of(sync_db, source_id)
    assert docs[f"{SITE}/c"]["status"] == "deleting"
    assert docs[f"{SITE}/a"]["status"] != "deleting" and docs[f"{SITE}/b"]["status"] != "deleting"
    assert source(sync_db, source_id)["sync"]["error"] is None


def test_sitemap_page_cap_follows_max_pages(sync_db, services, tmp_path):
    serve_site(services, *(f"/p{n}" for n in range(10)))
    config = {"type": "sitemap", "url": f"{SITE}/sitemap.xml", "max_pages": 4, "path_prefix": None}
    source_id = make_source(sync_db, type="sitemap", config=config)

    stats, _ = sync_once(sync_db, services, source_id, tmp_path)

    assert stats.found == 4 and len(docs_of(sync_db, source_id)) == 4


def test_sitemap_that_cannot_be_read_fails_the_run_and_removes_nothing(sync_db, services, tmp_path):
    from app.ports import FetchError

    source_id = sitemap_source(sync_db)
    add_doc(sync_db, source_id, f"{SITE}/a")
    serve_site(services)
    services.fetcher.pages[f"{SITE}/sitemap.xml"] = FetchError("http_404", "server answered 404")

    stats, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    row = source(sync_db, source_id)
    assert row["sync"]["status"] == "failed" and row["sync"]["error"]["code"] == "sitemap_not_found"
    assert enqueue.calls == [] and docs_of(sync_db, source_id)[f"{SITE}/a"]["status"] == "ready"


def test_sitemap_on_a_private_address_fails_the_run_and_upserts_nothing(
    sync_db, services, tmp_path
):
    from urllib.parse import urlsplit

    import httpx

    from app.adapters.fetcher import HttpFetcher
    from app.core.net import UnsafeURLError

    def guard(url):
        if urlsplit(url).hostname == "internal.corp":
            raise UnsafeURLError("host resolves to a non-public address")
        return ["93.184.216.34"]

    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(200, content=sitemap_xml("/a"))

    services.fetcher = HttpFetcher(
        max_bytes=1000, timeout_s=5, transport=httpx.MockTransport(handler), resolve=guard
    )
    config = {
        "type": "sitemap",
        "url": "https://internal.corp/sitemap.xml",
        "max_pages": 10,
        "path_prefix": None,
    }
    source_id = make_source(sync_db, type="sitemap", config=config)

    _, enqueue = sync_once(sync_db, services, source_id, tmp_path)

    row = source(sync_db, source_id)
    assert row["sync"]["status"] == "failed" and row["sync"]["error"]["code"] == "unsafe_url"
    assert requests == [] and enqueue.calls == []
    assert sync_db.documents.count_documents({}) == 0


# --- syncs that found nothing, or not everything ---


def test_sitemap_whose_urls_are_all_on_another_host_says_no_documents(sync_db, services, tmp_path):
    serve_site(services)
    body = "<urlset><url><loc>https://www.docs.example.com/a</loc></url></urlset>"
    page = services.fetcher.pages[f"{SITE}/sitemap.xml"]
    services.fetcher.pages[f"{SITE}/sitemap.xml"] = type(page)(page.url, body.encode(), "text/xml")
    source_id = sitemap_source(sync_db)

    stats, _ = sync_once(sync_db, services, source_id, tmp_path)

    row = source(sync_db, source_id)
    assert stats.found == 0 and row["sync"]["status"] == "idle"
    assert row["sync"]["error"]["code"] == "no_documents" and row["sync"]["error"]["message"]


def test_no_documents_message_includes_the_discovery_problem(
    sync_db, services, tmp_path, discovered
):
    discovered.result = Discovery([], ["sitemap x could not be read (http_500)"])
    source_id = make_source(sync_db)

    sync_once(sync_db, services, source_id, tmp_path)

    error = source(sync_db, source_id)["sync"]["error"]
    assert error["code"] == "no_documents" and "http_500" in error["message"]


def test_unreadable_child_sitemap_says_partial_discovery(sync_db, services, tmp_path):
    from app.ports import FetchError, FetchResult

    serve_site(services)
    index = "".join(f"<sitemap><loc>{SITE}/{n}.xml</loc></sitemap>" for n in ("one", "two"))
    services.fetcher.pages.update(
        {
            f"{SITE}/sitemap.xml": FetchResult(
                f"{SITE}/sitemap.xml", f"<sitemapindex>{index}</sitemapindex>".encode(), "text/xml"
            ),
            f"{SITE}/one.xml": FetchResult(f"{SITE}/one.xml", sitemap_xml("/a"), "text/xml"),
            f"{SITE}/two.xml": FetchError("http_404", "server answered 404"),
        }
    )
    source_id = sitemap_source(sync_db)

    stats, _ = sync_once(sync_db, services, source_id, tmp_path)

    row = source(sync_db, source_id)
    assert stats.queued == 1 and row["sync"]["status"] == "idle"
    assert row["sync"]["error"]["code"] == "partial_discovery"
    assert f"{SITE}/two.xml" in row["sync"]["error"]["message"]


def test_git_paths_that_match_nothing_say_no_documents(sync_db, services, tmp_path):
    from app.ports import FetchResult
    from tests.test_git_source import ARCHIVE, config, make_tar

    data = make_tar([("docs/a.md", "# A")])
    services.fetcher.pages = {ARCHIVE: FetchResult(ARCHIVE, data, "application/x-gzip")}
    source_id = make_source(sync_db, type="git", config=config(paths=["nope"]).model_dump())

    stats, _ = sync_once(sync_db, services, source_id, tmp_path)

    row = source(sync_db, source_id)
    assert stats.found == 0 and row["sync"]["status"] == "idle"
    assert row["sync"]["error"]["code"] == "no_documents"
