"""Every project-scoped endpoint must hide other users' projects behind a 404."""

from datetime import UTC, datetime

import pytest
from bson import ObjectId

PDF_BYTES = b"%PDF-1.4\n%test\n"


@pytest.fixture
async def foreign(db):
    """A project with one document, one message and one thread, owned by user_a."""
    project_id = ObjectId()
    pid = str(project_id)
    await db.projects.insert_one({"_id": project_id, "user_id": "user_a", "name": "secret"})
    doc = await db.documents.insert_one({"project_id": pid, "filename": "a.pdf"})
    message = await db.messages.insert_one(
        {
            "project_id": pid,
            "thread_id": str(ObjectId()),
            "user_id": "user_a",
            "role": "assistant",
            "status": "complete",
            "content": "hi",
        }
    )
    thread = await db.threads.insert_one(
        {
            "project_id": pid,
            "user_id": "user_a",
            "title": "t",
            "title_set": True,
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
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
            "user_id": "user_a",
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
    # The seeded message points at a thread that does not exist; use the real thread.
    await db.messages.update_one(
        {"_id": ObjectId(foreign["mid"])}, {"$set": {"thread_id": foreign["tid"]}}
    )
    assert (await client.delete(f"/api/messages/{foreign['mid']}/feedback")).status_code == 204

    await db.projects.update_one(
        {"_id": ObjectId(foreign["pid"])}, {"$set": {"status": "deleting"}}
    )
    response = await client.delete(f"/api/messages/{foreign['mid']}/feedback")

    assert response.status_code == 404
    assert response.json() == {"detail": "message not found"}
