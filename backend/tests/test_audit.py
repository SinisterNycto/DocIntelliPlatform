"""The audit log: what is recorded, who can read it, and that it never gets in the way."""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId
from pymongo.asynchronous.collection import AsyncCollection

from app.core.workspace import Principal
from app.services import audit
from tests.test_sources_api import URL, add_document, add_source, create

PDF = b"%PDF-1.4\n% test document\n"


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))


async def make_project(db, user="user_a", org_id=None, name="docs") -> str:
    row = {"user_id": user, "name": name}
    if org_id:
        row["org_id"] = org_id
    return str((await db.projects.insert_one(row)).inserted_id)


async def entries(db, **query) -> list[dict]:
    return [e async for e in db.audit_log.find(query).sort("_id", 1)]


async def add_entry(db, user="user_a", org_id=None, action="project.create", age_s=0, label="x"):
    return (
        await db.audit_log.insert_one(
            {
                "org_id": org_id,
                "user_id": user,
                "action": action,
                "target_id": "t",
                "project_id": None,
                "label": label,
                "at": datetime.now(UTC) - timedelta(seconds=age_s),
            }
        )
    ).inserted_id


# --- what each action records ---------------------------------------------------------------


async def test_project_create_and_delete(client, db, login, celery_tasks):
    login("user_a")
    created = (await client.post("/api/projects", json={"name": "Guides"})).json()
    await client.delete(f"/api/projects/{created['id']}")

    rows = await entries(db)

    assert [(r["action"], r["target_id"], r["project_id"], r["label"]) for r in rows] == [
        ("project.create", created["id"], created["id"], "Guides"),
        ("project.delete", created["id"], created["id"], "Guides"),
    ]
    assert all(r["user_id"] == "user_a" and r.get("org_id") is None for r in rows)
    assert all(isinstance(r["at"], datetime) for r in rows)


async def test_source_create_update_sync_delete(client, db, login, celery_tasks):
    login("user_a")
    project_id = await make_project(db)
    source_id = (await create(client, project_id)).json()["id"]
    await db.sources.update_one({"_id": ObjectId(source_id)}, {"$set": {"sync.status": "idle"}})
    await client.patch(f"/api/sources/{source_id}", json={"schedule": "daily"})
    await client.post(f"/api/sources/{source_id}/sync")
    await client.delete(f"/api/sources/{source_id}")

    rows = await entries(db)

    assert [(r["action"], r["target_id"], r["project_id"], r["label"]) for r in rows] == [
        (action, source_id, project_id, URL)
        for action in ("source.create", "source.update", "source.sync", "source.delete")
    ]


async def test_document_upload_and_delete(client, db, login, celery_tasks):
    login("user_a")
    project_id = await make_project(db)
    uploaded = await client.post(
        f"/api/projects/{project_id}/uploads", files={"file": ("guide.pdf", PDF, "application/pdf")}
    )
    document_id = uploaded.json()["document_id"]
    await client.delete(f"/api/documents/{document_id}")

    rows = await entries(db)

    assert [(r["action"], r["target_id"], r["project_id"], r["label"]) for r in rows] == [
        ("document.upload", document_id, project_id, "guide.pdf"),
        ("document.delete", document_id, project_id, "guide.pdf"),
    ]


async def test_organization_actions_carry_the_org_and_the_actor(client, db, login, celery_tasks):
    login("admin_1", "org_1", "admin")

    await client.post("/api/projects", json={"name": "ours"})

    (row,) = await entries(db)
    assert (row["org_id"], row["user_id"]) == ("org_1", "admin_1")
    assert set(row) == {
        "_id",
        "org_id",
        "user_id",
        "action",
        "target_id",
        "project_id",
        "label",
        "at",
    }


# --- refused actions write nothing ----------------------------------------------------------


async def test_refused_actions_write_nothing(client, db, login, celery_tasks):
    foreign = await make_project(db, user="user_b")
    org_project = await make_project(db, user="admin_1", org_id="org_1")
    login("user_a")
    assert (await client.delete(f"/api/projects/{foreign}")).status_code == 404  # 404
    assert (
        await client.post(
            f"/api/projects/{foreign}/uploads", files={"file": ("a.pdf", PDF, "application/pdf")}
        )
    ).status_code == 404
    mine = await make_project(db)
    assert (await create(client, mine)).status_code == 202
    assert (await create(client, mine)).status_code == 409  # already exists
    login("member_1", "org_1", "member")
    assert (await client.post("/api/projects", json={"name": "x"})).status_code == 403
    assert (await client.delete(f"/api/projects/{org_project}")).status_code == 403
    source_id = await add_source(db, org_project, status="idle")
    assert (await client.post(f"/api/sources/{source_id}/sync")).status_code == 403
    assert (await client.delete(f"/api/sources/{source_id}")).status_code == 403
    document_id = await add_document(db, org_project, source_id, "https://d.example/a")
    assert (await client.delete(f"/api/documents/{document_id}")).status_code == 403

    rows = await entries(db)

    assert [r["action"] for r in rows] == ["source.create"]  # only the one that succeeded


async def test_rate_limited_project_create_writes_nothing(client, db, login):
    login("user_a")
    statuses = [
        (await client.post("/api/projects", json={"name": f"p{i}"})).status_code for i in range(11)
    ]

    assert statuses[-1] == 429
    assert await db.audit_log.count_documents({}) == 10


async def test_a_running_sync_conflict_writes_nothing(client, db, login, celery_tasks):
    login("user_a")
    project_id = await make_project(db)
    source_id = await add_source(db, project_id, status="running")

    response = await client.post(f"/api/sources/{source_id}/sync")

    assert response.status_code == 409
    assert await db.audit_log.count_documents({}) == 0


# --- reading ----------------------------------------------------------------------------------


async def test_member_cannot_read_the_organization_log(client, db, login):
    await add_entry(db, org_id="org_1")
    login("member_1", "org_1", "member")

    response = await client.get("/api/audit")

    assert response.status_code == 403
    assert response.json()["detail"] == "admins only"


async def test_admin_sees_every_members_entries_of_this_organization_only(client, db, login):
    await add_entry(db, user="admin_1", org_id="org_1", label="a", age_s=3)
    await add_entry(db, user="member_1", org_id="org_1", label="b", age_s=2)
    await add_entry(db, user="admin_1", org_id="org_2", label="other org", age_s=1)
    await add_entry(db, user="admin_1", org_id=None, label="personal")
    login("admin_1", "org_1", "admin")

    body = (await client.get("/api/audit")).json()

    assert [(i["user_id"], i["label"]) for i in body["items"]] == [
        ("member_1", "b"),
        ("admin_1", "a"),
    ]
    assert body["next_cursor"] is None
    assert set(body["items"][0]) == {
        "id",
        "user_id",
        "action",
        "target_id",
        "project_id",
        "label",
        "at",
    }


async def test_personal_caller_sees_only_their_own_personal_entries(client, db, login):
    await add_entry(db, user="user_a", label="mine")
    await add_entry(db, user="user_b", label="theirs")
    await add_entry(db, user="user_a", org_id="org_1", label="org one")
    login("user_a")

    body = (await client.get("/api/audit")).json()

    assert [i["label"] for i in body["items"]] == ["mine"]


async def test_pages_are_newest_first_and_follow_the_cursor(client, db, login):
    for n in range(5):
        await add_entry(db, label=f"e{n}", age_s=100 - n)
    login("user_a")

    first = (await client.get("/api/audit", params={"limit": 2})).json()
    second = (
        await client.get("/api/audit", params={"limit": 2, "cursor": first["next_cursor"]})
    ).json()
    third = (
        await client.get("/api/audit", params={"limit": 2, "cursor": second["next_cursor"]})
    ).json()

    assert [i["label"] for i in first["items"]] == ["e4", "e3"]
    assert [i["label"] for i in second["items"]] == ["e2", "e1"]
    assert [i["label"] for i in third["items"]] == ["e0"]
    assert third["next_cursor"] is None


async def test_entries_with_the_same_time_are_not_skipped(client, db, login):
    at = datetime.now(UTC)
    for n in range(3):
        await db.audit_log.insert_one(
            {
                "org_id": None,
                "user_id": "user_a",
                "action": "project.create",
                "target_id": "t",
                "project_id": None,
                "label": f"e{n}",
                "at": at,
            }
        )
    login("user_a")

    first = (await client.get("/api/audit", params={"limit": 2})).json()
    second = (
        await client.get("/api/audit", params={"limit": 2, "cursor": first["next_cursor"]})
    ).json()

    labels = [i["label"] for i in first["items"] + second["items"]]
    assert sorted(labels) == ["e0", "e1", "e2"]


async def test_bad_cursor_and_limit(client, login):
    login("user_a")

    assert (await client.get("/api/audit", params={"cursor": "nope"})).status_code == 400
    assert (await client.get("/api/audit", params={"limit": 0})).status_code == 422
    assert (await client.get("/api/audit", params={"limit": 101})).status_code == 422


@pytest.mark.parametrize("method", ["put", "patch", "delete", "post"])
@pytest.mark.parametrize("path", ["/api/audit", "/api/audit/abc"])
async def test_entries_cannot_be_changed_or_deleted(client, db, login, method, path):
    entry_id = await add_entry(db)
    login("user_a")

    response = await client.request(method.upper(), path.replace("abc", str(entry_id)))

    assert response.status_code in (404, 405)
    assert await db.audit_log.count_documents({}) == 1


async def test_indexes(db):
    keys = [tuple(i["key"].items()) async for i in await db.audit_log.list_indexes()]

    assert (("org_id", 1), ("user_id", 1), ("at", -1), ("_id", -1)) in keys
    assert (("org_id", 1), ("at", -1), ("_id", -1)) in keys


# --- a failing write never fails the action ---------------------------------------------------


@pytest.fixture
def failing_audit_inserts(monkeypatch):
    original = AsyncCollection.insert_one

    async def insert_one(self, document, *args, **kwargs):
        if self.name == "audit_log":
            raise RuntimeError("disk on fire: secret label")
        return await original(self, document, *args, **kwargs)

    monkeypatch.setattr(AsyncCollection, "insert_one", insert_one)


async def test_a_failing_write_does_not_fail_the_action_and_is_logged(
    client, db, login, failing_audit_inserts, caplog
):
    login("user_a")

    with caplog.at_level(logging.ERROR, logger="app.services.audit"):
        response = await client.post("/api/projects", json={"name": "docs"})

    assert response.status_code == 201
    assert await db.projects.count_documents({}) == 1
    assert await db.audit_log.count_documents({}) == 0
    (record,) = [r for r in caplog.records if r.name == "app.services.audit"]
    assert "project.create" in record.getMessage()
    assert "secret label" not in record.getMessage() + str(record.exc_info)


async def test_record_never_raises(db, failing_audit_inserts):
    await audit.record(db, Principal("user_a"), "project.create", "t", "label")


# --- deletion ----------------------------------------------------------------------------------


async def test_user_deleted_removes_their_personal_entries_and_keeps_organization_ones(db):
    from app.services.projects import request_user_deletion

    await add_entry(db, user="user_a", label="personal")
    await add_entry(db, user="user_a", org_id="org_1", label="org")
    await add_entry(db, user="user_b", label="other")

    await request_user_deletion(db, "user_a")

    assert sorted(e["label"] for e in await entries(db)) == ["org", "other"]


async def test_organization_deleted_removes_that_organizations_entries(db):
    from app.services.projects import request_org_deletion

    await add_entry(db, user="user_a", org_id="org_1", label="one")
    await add_entry(db, user="user_b", org_id="org_1", label="one too")
    await add_entry(db, user="user_a", org_id="org_2", label="two")
    await add_entry(db, user="user_a", label="personal")

    await request_org_deletion(db, "org_1")

    assert sorted(e["label"] for e in await entries(db)) == ["personal", "two"]


@pytest.mark.parametrize("empty", ["", None, "  "])
async def test_organization_deletion_without_an_id_removes_no_entries(db, empty):
    from app.services.projects import request_org_deletion

    await add_entry(db, label="personal")
    await add_entry(db, org_id="org_1", label="org")

    await request_org_deletion(db, empty)

    assert await db.audit_log.count_documents({}) == 2


async def test_user_deletion_without_an_id_removes_no_entries(db):
    from app.services.projects import request_user_deletion

    await add_entry(db, label="personal")

    await request_user_deletion(db, "")

    assert await db.audit_log.count_documents({}) == 1
