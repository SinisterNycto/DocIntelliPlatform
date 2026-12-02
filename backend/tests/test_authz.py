"""Every project-scoped endpoint must hide other users' projects behind a 404."""

from datetime import UTC, datetime

import pytest
from bson import ObjectId

PDF_BYTES = b"%PDF-1.4\n%test\n"


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))


async def seed_project(db, org_id=None, owner="user_a"):
    """A project with one document, one message, one thread and one source, all by `owner`."""
    project_id = ObjectId()
    pid = str(project_id)
    project = {
        "_id": project_id,
        "user_id": owner,
        "name": "secret",
        "created_at": datetime.now(UTC),
    }
    if org_id:
        project["org_id"] = org_id
    await db.projects.insert_one(project)
    doc = await db.documents.insert_one(
        {
            "project_id": pid,
            "kind": "upload",
            "filename": "a.pdf",
            "status": "ready",
            "created_at": datetime.now(UTC),
        }
    )
    thread = await db.threads.insert_one(
        {
            "project_id": pid,
            "user_id": owner,
            "title": "t",
            "title_set": True,
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
        }
    )
    message = await db.messages.insert_one(
        {
            "project_id": pid,
            "thread_id": str(thread.inserted_id),
            "user_id": owner,
            "role": "assistant",
            "status": "complete",
            "content": "hi",
            "created_at": datetime.now(UTC),
        }
    )
    await db.query_traces.insert_one(
        {
            "message_id": message.inserted_id,
            "query": "q",
            "retrieval_mode": "dense",
            "created_at": datetime.now(UTC),
        }
    )
    await db.chunks.insert_one(
        {
            "_id": f"{doc.inserted_id}:1:0",
            "project_id": pid,
            "document_id": str(doc.inserted_id),
            "version": 1,
            "ordinal": 0,
            "text": "secret passage",
        }
    )
    source = await db.sources.insert_one(
        {
            "project_id": pid,
            "user_id": owner,
            "type": "url",
            "key": "url:https://93.184.216.34/",
            "config": {"type": "url", "url": "https://93.184.216.34/"},
            "sync": {"schedule": "off", "status": "idle", "run_id": "r0", "stats": {}},
            "created_at": datetime.now(UTC),
        }
    )
    return {
        "pid": pid,
        "sid": str(source.inserted_id),
        "did": str(doc.inserted_id),
        "tid": str(thread.inserted_id),
        "mid": str(message.inserted_id),
        "cid": f"{doc.inserted_id}:1:0",
    }


@pytest.fixture
async def foreign(db):
    """A personal project of user_a."""
    return await seed_project(db)


@pytest.fixture
async def org_project(db):
    """A project of organization org_1 that user_a created."""
    return await seed_project(db, org_id="org_1")


ENDPOINTS = {
    "get_project": lambda c, f: c.get(f"/api/projects/{f['pid']}"),
    "delete_project": lambda c, f: c.delete(f"/api/projects/{f['pid']}"),
    "list_documents": lambda c, f: c.get(f"/api/projects/{f['pid']}/documents"),
    "get_document": lambda c, f: c.get(f"/api/documents/{f['did']}"),
    "create_source": lambda c, f: c.post(
        f"/api/projects/{f['pid']}/sources",
        json={"type": "url", "url": "https://93.184.216.34/other"},
    ),
    "list_sources": lambda c, f: c.get(f"/api/projects/{f['pid']}/sources"),
    "get_source": lambda c, f: c.get(f"/api/sources/{f['sid']}"),
    "update_source": lambda c, f: c.patch(f"/api/sources/{f['sid']}", json={"schedule": "daily"}),
    "sync_source_now": lambda c, f: c.post(f"/api/sources/{f['sid']}/sync"),
    "delete_source": lambda c, f: c.delete(f"/api/sources/{f['sid']}"),
    "upload_file": lambda c, f: c.post(
        f"/api/projects/{f['pid']}/uploads",
        files={"file": ("x.pdf", PDF_BYTES, "application/pdf")},
    ),
    "upload_markdown": lambda c, f: c.post(
        f"/api/projects/{f['pid']}/uploads",
        files={"file": ("x.md", b"# x\n", "text/markdown")},
    ),
    "delete_document": lambda c, f: c.delete(f"/api/documents/{f['did']}"),
    "send_message": lambda c, f: c.post(
        f"/api/threads/{f['tid']}/messages", json={"content": "hi"}
    ),
    "list_threads": lambda c, f: c.get(f"/api/projects/{f['pid']}/threads"),
    "create_thread": lambda c, f: c.post(f"/api/projects/{f['pid']}/threads", json={}),
    "get_thread": lambda c, f: c.get(f"/api/threads/{f['tid']}"),
    "rename_thread": lambda c, f: c.patch(f"/api/threads/{f['tid']}", json={"title": "x"}),
    "delete_thread": lambda c, f: c.delete(f"/api/threads/{f['tid']}"),
    "list_messages": lambda c, f: c.get(f"/api/threads/{f['tid']}/messages"),
    "get_message_trace": lambda c, f: c.get(f"/api/messages/{f['mid']}/trace"),
    "set_feedback": lambda c, f: c.put(
        f"/api/messages/{f['mid']}/feedback", json={"rating": "down"}
    ),
    "clear_feedback": lambda c, f: c.delete(f"/api/messages/{f['mid']}/feedback"),
    "list_feedback": lambda c, f: c.get(f"/api/projects/{f['pid']}/feedback"),
    "get_chunk": lambda c, f: c.get(f"/api/chunks/{f['cid']}"),
    "search_project": lambda c, f: c.post(
        f"/api/projects/{f['pid']}/search", json={"query": "secret"}
    ),
}


@pytest.mark.parametrize("endpoint", list(ENDPOINTS))
async def test_foreign_project_is_404(client, db, login, foreign, celery_tasks, endpoint):
    login("user_b")

    response = await ENDPOINTS[endpoint](client, foreign)

    assert response.status_code == 404
    assert await db.projects.count_documents({}) == 1
    assert await db.documents.count_documents({}) == 1
    assert await db.messages.count_documents({}) == 1
    assert await db.threads.count_documents({}) == 1
    assert await db.sources.count_documents({}) == 1
    assert (await db.sources.find_one())["sync"]["status"] == "idle"
    assert (await db.threads.find_one())["title"] == "t"
    assert await db.projects.count_documents({"status": "deleting"}) == 0
    assert await db.documents.count_documents({"status": "deleting"}) == 0
    assert celery_tasks.calls == []


async def test_missing_and_foreign_project_identical(client, login, foreign):
    login("user_b")

    foreign_response = await client.get(f"/api/projects/{foreign['pid']}")
    missing_response = await client.get(f"/api/projects/{ObjectId()}")

    assert foreign_response.status_code == missing_response.status_code == 404
    assert foreign_response.content == missing_response.content


@pytest.mark.parametrize("call", ["get", "delete"])
async def test_missing_malformed_and_foreign_document_identical(client, login, foreign, call):
    login("user_b")
    send = getattr(client, call)

    foreign_response = await send(f"/api/documents/{foreign['did']}")
    missing_response = await send(f"/api/documents/{ObjectId()}")
    malformed_response = await send("/api/documents/not-an-id")

    assert foreign_response.status_code == missing_response.status_code == 404
    assert foreign_response.content == missing_response.content == malformed_response.content


async def test_document_of_a_project_being_deleted_is_404(client, db, login, foreign):
    await db.projects.update_one({}, {"$set": {"status": "deleting"}})
    login("user_a")

    response = await client.get(f"/api/documents/{foreign['did']}")

    assert response.status_code == 404


async def test_missing_and_foreign_message_identical(client, db, login, foreign):
    """Also a message of user A whose thread is gone, and one whose project is being deleted."""
    orphan = await db.messages.insert_one(
        {"project_id": foreign["pid"], "thread_id": str(ObjectId()), "user_id": "user_a"}
    )
    login("user_b")
    ids = [foreign["mid"], str(ObjectId()), "not-an-id", str(orphan.inserted_id)]

    responses = [
        await client.put(f"/api/messages/{i}/feedback", json={"rating": "up"}) for i in ids
    ]
    responses += [await client.get(f"/api/messages/{i}/trace") for i in ids]

    assert {r.status_code for r in responses} == {404}
    assert {r.content for r in responses} == {b'{"detail":"message not found"}'}
    assert "feedback" not in await db.messages.find_one({"_id": ObjectId(foreign["mid"])})


async def test_message_of_deleting_project_is_404_for_its_owner(client, db, login, foreign):
    login("user_a")
    assert (await client.delete(f"/api/messages/{foreign['mid']}/feedback")).status_code == 204

    await db.projects.update_one(
        {"_id": ObjectId(foreign["pid"])}, {"$set": {"status": "deleting"}}
    )
    response = await client.delete(f"/api/messages/{foreign['mid']}/feedback")

    assert response.status_code == 404
    assert response.json() == {"detail": "message not found"}


ADMIN_ONLY = {
    "delete_project",
    "create_source",
    "update_source",
    "sync_source_now",
    "delete_source",
    "upload_file",
    "upload_markdown",
    "delete_document",
}

OUTSIDERS = {
    "another_users_personal_workspace": ("user_b", None, None),
    "same_user_another_organization": ("user_a", "org_2", "admin"),
    "same_user_personal": ("user_a", None, None),
    "another_organization_member": ("user_b", "org_2", "member"),
}


async def counts(db):
    return {
        name: await db[name].count_documents({})
        for name in ("projects", "documents", "messages", "threads", "sources")
    }


@pytest.mark.parametrize("endpoint", list(ENDPOINTS))
@pytest.mark.parametrize("who", list(OUTSIDERS))
async def test_organization_project_is_404_outside_its_workspace(
    client, db, login, org_project, celery_tasks, endpoint, who
):
    login(*OUTSIDERS[who])
    before = await counts(db)

    response = await ENDPOINTS[endpoint](client, org_project)

    assert response.status_code == 404
    assert await counts(db) == before
    assert await db.projects.count_documents({"status": "deleting"}) == 0
    assert celery_tasks.calls == []


@pytest.mark.parametrize("endpoint", list(ENDPOINTS))
async def test_organization_admin_may_use_every_endpoint(
    client, db, login, org_project, celery_tasks, endpoint
):
    # Threads and messages are private to their author, so the admin is that author here.
    login("user_a", "org_1", "admin")

    response = await ENDPOINTS[endpoint](client, org_project)

    assert response.status_code < 400, response.text


@pytest.mark.parametrize("endpoint", list(ENDPOINTS))
async def test_organization_member(client, db, login, org_project, celery_tasks, endpoint):
    login("user_a", "org_1", "member")
    before = await counts(db)

    response = await ENDPOINTS[endpoint](client, org_project)

    if endpoint in ADMIN_ONLY:
        assert response.status_code == 403
        assert response.json() == {"detail": "admins only"}
        assert await counts(db) == before
        assert celery_tasks.calls == []
    else:
        assert response.status_code < 400, response.text


async def test_unknown_role_is_a_member(client, login, org_project):
    login("user_a", "org_1", "basic_member")

    assert (await client.get(f"/api/projects/{org_project['pid']}")).status_code == 200
    assert (await client.delete(f"/api/projects/{org_project['pid']}")).status_code == 403


async def test_foreign_and_missing_are_identical_for_a_member(client, login, org_project):
    login("user_b", "org_2", "member")

    foreign_response = await client.delete(f"/api/projects/{org_project['pid']}")
    missing_response = await client.delete(f"/api/projects/{ObjectId()}")

    assert foreign_response.status_code == missing_response.status_code == 404
    assert foreign_response.content == missing_response.content


async def test_creator_who_left_the_organization_gets_404(client, login, org_project):
    login("user_a")  # a personal token now

    for call in (
        client.get(f"/api/projects/{org_project['pid']}"),
        client.get(f"/api/threads/{org_project['tid']}"),
        client.get(f"/api/sources/{org_project['sid']}"),
        client.get(f"/api/chunks/{org_project['cid']}"),
    ):
        assert (await call).status_code == 404


async def test_personal_and_organization_listings_are_separate(client, db, login, org_project):
    personal = await seed_project(db)
    login("user_a")
    listed = (await client.get("/api/projects")).json()
    assert [p["id"] for p in listed] == [personal["pid"]]

    login("user_a", "org_1", "admin")
    listed = (await client.get("/api/projects")).json()
    assert [p["id"] for p in listed] == [org_project["pid"]]

    login("user_c", "org_1", "member")
    listed = (await client.get("/api/projects")).json()
    assert [p["id"] for p in listed] == [org_project["pid"]]


async def test_member_cannot_read_another_members_thread_or_message(client, db, login, org_project):
    login("user_b", "org_1", "member")

    responses = [
        await client.get(f"/api/threads/{org_project['tid']}"),
        await client.get(f"/api/threads/{org_project['tid']}/messages"),
        await client.patch(f"/api/threads/{org_project['tid']}", json={"title": "x"}),
        await client.delete(f"/api/threads/{org_project['tid']}"),
        await client.post(f"/api/threads/{org_project['tid']}/messages", json={"content": "hi"}),
        await client.get(f"/api/messages/{org_project['mid']}/trace"),
        await client.put(f"/api/messages/{org_project['mid']}/feedback", json={"rating": "up"}),
        await client.delete(f"/api/messages/{org_project['mid']}/feedback"),
    ]

    assert {r.status_code for r in responses} == {404}
    assert (await client.get(f"/api/projects/{org_project['pid']}/threads")).json()["items"] == []
    assert (await client.get(f"/api/projects/{org_project['pid']}/feedback")).json()["items"] == []
    assert await db.threads.count_documents({}) == 1


async def test_member_sees_shared_sources_and_documents_made_by_an_admin(
    client, login, org_project
):
    login("user_b", "org_1", "member")

    sources = (await client.get(f"/api/projects/{org_project['pid']}/sources")).json()
    source = await client.get(f"/api/sources/{org_project['sid']}")
    document = await client.get(f"/api/documents/{org_project['did']}")

    assert len(sources) == 1
    assert source.status_code == document.status_code == 200
