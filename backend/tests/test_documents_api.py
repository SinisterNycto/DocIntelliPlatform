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

    response = await client.get(f"/api/projects/{project_id}/documents")

    assert response.status_code == 200
    rows = response.json()
    assert [r["url"] for r in rows] == ["https://docs.example.com/newer", URL]  # newest first
    assert set(rows[0]) == {
        "id",
        "project_id",
        "source_id",
        "kind",
        "filename",
        "url",
        "title",
        "status",
        "progress",
        "error",
        "chunk_count",
        "created_at",
        "updated_at",
    }
    assert (rows[0]["status"], rows[0]["kind"]) == ("failed", "url")
    assert rows[0]["error"] == {"code": "http_404", "message": "not found"}
    assert rows[1]["progress"] == {"done": 0, "total": 0} and rows[1]["error"] is None
    assert rows[1]["source_id"] is None


async def test_list_documents_filters_by_source_and_status(client, db, services, project_id):
    from tests.seed import seed_document

    first = await seed_document(db, services, project_id, ["a"], uri="https://x.dev/a")
    second = await seed_document(db, services, project_id, ["b"], uri="https://x.dev/b")
    third = await seed_document(db, services, project_id, ["c"], uri="https://x.dev/c")
    await db.documents.update_many(
        {"_id": {"$in": [ObjectId(first), ObjectId(second)]}}, {"$set": {"source_id": "s1"}}
    )
    await db.documents.update_one({"_id": ObjectId(second)}, {"$set": {"status": "failed"}})

    async def ids(query):
        rows = (await client.get(f"/api/projects/{project_id}/documents{query}")).json()
        return {r["id"] for r in rows}

    assert await ids("") == {first, second, third}
    assert await ids("?source_id=s1") == {first, second}
    assert await ids("?status=failed") == {second}
    assert await ids("?source_id=s1&status=ready") == {first}
    assert await ids("?source_id=nope") == set()
    assert (
        await client.get(f"/api/projects/{project_id}/documents?status=bogus")
    ).status_code == 422


async def test_list_documents_is_capped_at_the_project_quota(
    client, db, services, project_id, monkeypatch
):
    from tests.seed import seed_document

    monkeypatch.setattr(settings, "MAX_DOCUMENTS_PER_PROJECT", 2)
    for n in range(3):
        await seed_document(db, services, project_id, ["x"], uri=f"https://x.dev/{n}")

    rows = (await client.get(f"/api/projects/{project_id}/documents")).json()

    assert len(rows) == 2


async def test_get_document(client, db, services, project_id):
    from tests.seed import seed_document

    doc_id = await seed_document(
        db,
        services,
        project_id,
        ["a", "b"],
        kind="git",
        uri="git:s1:docs/a.md",
        filename="o/r/docs/a.md",
        display_url="https://github.com/o/r/blob/main/docs/a.md",
    )

    response = await client.get(f"/api/documents/{doc_id}")

    assert response.status_code == 200
    body = response.json()
    assert (body["id"], body["project_id"], body["kind"]) == (doc_id, project_id, "git")
    assert body["url"] == "https://github.com/o/r/blob/main/docs/a.md"
    assert (body["filename"], body["chunk_count"], body["status"]) == ("o/r/docs/a.md", 2, "ready")


async def test_get_missing_malformed_or_foreign_document_is_one_404(
    client, db, services, project_id, login
):
    from tests.seed import seed_document

    doc_id = await seed_document(db, services, project_id, ["a"])
    login("user_b")

    bodies = {
        (await client.get(f"/api/documents/{ref}")).content
        for ref in (doc_id, str(ObjectId()), "not-an-id")
    }

    assert len(bodies) == 1
    assert (await client.get(f"/api/documents/{doc_id}")).status_code == 404


async def test_old_list_route_is_gone(client, project_id):
    response = await client.get(f"/api/documents/project/{project_id}")

    assert response.status_code == 404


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
