import threading

import pytest
from bson import ObjectId

from app.core.config import settings

URL = "https://docs.example.com/guide"


@pytest.fixture
async def project_id(db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_a", "name": "p"})
    return str(oid)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """The API's SSRF check resolves DNS; treat every test host as public."""
    from app.api import documents

    monkeypatch.setattr(documents, "assert_public_http_url", lambda url: None)


async def ingest(client, project_id, url=URL):
    return await client.post("/api/documents/url", json={"project_id": project_id, "url": url})


async def test_ingest_url_enqueues_version(client, db, project_id, celery_tasks):
    response = await ingest(client, project_id)

    assert response.status_code == 200
    body = response.json()
    assert body["version"] == 1
    assert celery_tasks.calls == [("ingest", body["document_id"], 1)]
    doc = await db.documents.find_one({"_id": ObjectId(body["document_id"])})
    assert (doc["kind"], doc["uri"], doc["filename"], doc["status"]) == ("url", URL, URL, "queued")


async def test_resubmitting_url_bumps_version(client, db, project_id, celery_tasks):
    first = (await ingest(client, project_id)).json()
    second = (await ingest(client, project_id)).json()

    assert (second["document_id"], second["version"]) == (first["document_id"], 2)
    assert await db.documents.count_documents({}) == 1


async def test_quota_ignores_reingest(client, db, project_id, monkeypatch, celery_tasks):
    monkeypatch.setattr(settings, "MAX_DOCUMENTS_PER_PROJECT", 1)
    assert (await ingest(client, project_id)).status_code == 200

    new = await ingest(client, project_id, "https://docs.example.com/other")
    known = await ingest(client, project_id)

    assert new.status_code == 403
    assert known.status_code == 200


async def test_ingest_deleting_document_conflict(client, db, project_id, celery_tasks):
    doc_id = (await ingest(client, project_id)).json()["document_id"]
    await db.documents.update_one({"_id": ObjectId(doc_id)}, {"$set": {"status": "deleting"}})

    response = await ingest(client, project_id)

    assert response.status_code == 409
    assert response.json() == {"detail": "document is being deleted"}
    assert len(celery_tasks.calls) == 1


async def test_list_documents_shape(client, db, project_id):
    await ingest(client, project_id)
    second = (await ingest(client, project_id, "https://docs.example.com/newer")).json()
    await db.documents.update_one(
        {"_id": ObjectId(second["document_id"])},
        {"$set": {"status": "failed", "error": {"code": "http_404", "message": "not found"}}},
    )

    response = await client.get(f"/api/documents/project/{project_id}")

    assert response.status_code == 200
    rows = response.json()
    assert [r["url"] for r in rows] == ["https://docs.example.com/newer", URL]  # newest first
    assert set(rows[0]) == {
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
    assert (rows[0]["status"], rows[0]["error_message"]) == ("failed", "not found")
    assert rows[1]["progress"] == {"done": 0, "total": 0}


async def test_enqueue_runs_off_the_event_loop(monkeypatch, celery_tasks):
    from app.tasks import ingestion

    seen = []
    monkeypatch.setattr(
        ingestion.ingest_document,
        "delay",
        lambda *args: seen.append((args, threading.current_thread() is threading.main_thread())),
    )

    await celery_tasks.real_enqueue_ingest("doc1", 3)

    assert seen == [(("doc1", 3), False)]


async def test_ingest_into_a_project_indexed_with_another_embedder_is_409(
    client, db, login, celery_tasks
):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one(
        {"_id": oid, "user_id": "user_a", "name": "p", "embedder_id": "BAAI/bge-small-en-v1.5"}
    )

    response = await ingest(client, str(oid))

    assert response.status_code == 409
    assert "new project" in response.json()["detail"]
    assert celery_tasks.calls == []  # nothing was queued, so no second index is started
    assert await db.documents.count_documents({}) == 0
