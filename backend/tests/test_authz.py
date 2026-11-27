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
    await db.messages.insert_one({"project_id": pid, "role": "user", "content": "hi"})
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
    return {"pid": pid, "did": str(doc.inserted_id), "tid": str(thread.inserted_id)}


ENDPOINTS = {
    "get_project": lambda c, f: c.get(f"/api/projects/{f['pid']}"),
    "delete_project": lambda c, f: c.delete(f"/api/projects/{f['pid']}"),
    "list_documents": lambda c, f: c.get(f"/api/documents/project/{f['pid']}"),
    "ingest_url": lambda c, f: c.post(
        "/api/documents/url", json={"project_id": f["pid"], "url": "https://93.184.216.34/"}
    ),
    "upload": lambda c, f: c.post(
        f"/api/documents/upload?project_id={f['pid']}",
        files={"file": ("x.pdf", PDF_BYTES, "application/pdf")},
    ),
    "delete_document": lambda c, f: c.delete(f"/api/documents/{f['did']}"),
    "chat_history": lambda c, f: c.get(f"/api/chat/project/{f['pid']}"),
    "send_message_v1": lambda c, f: c.post(
        "/api/chat/", json={"project_id": f["pid"], "content": "hi"}
    ),
    "send_message": lambda c, f: c.post(
        f"/api/threads/{f['tid']}/messages", json={"content": "hi"}
    ),
    "list_threads": lambda c, f: c.get(f"/api/projects/{f['pid']}/threads"),
    "create_thread": lambda c, f: c.post(f"/api/projects/{f['pid']}/threads", json={}),
    "get_thread": lambda c, f: c.get(f"/api/threads/{f['tid']}"),
    "rename_thread": lambda c, f: c.patch(f"/api/threads/{f['tid']}", json={"title": "x"}),
    "delete_thread": lambda c, f: c.delete(f"/api/threads/{f['tid']}"),
    "list_messages": lambda c, f: c.get(f"/api/threads/{f['tid']}/messages"),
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


async def test_missing_and_foreign_document_identical(client, login, foreign):
    login("user_b")

    foreign_response = await client.delete(f"/api/documents/{foreign['did']}")
    missing_response = await client.delete(f"/api/documents/{ObjectId()}")

    assert foreign_response.status_code == missing_response.status_code == 404
    assert foreign_response.content == missing_response.content
