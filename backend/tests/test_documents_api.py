import threading

import pytest
from bson import ObjectId

from app.core.config import settings
from app.ingest.state import upsert_document

URL = "https://docs.example.com/guide"


@pytest.fixture
async def project_id(db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_a", "name": "p"})
    return str(oid)


async def add_url_document(db, project_id, url=URL):
    doc_id, _, _ = await upsert_document(db, project_id, "url", url, url)
    return doc_id


async def test_list_documents_shape(client, db, project_id):
    await add_url_document(db, project_id)
    second = await add_url_document(db, project_id, "https://docs.example.com/newer")
    await db.documents.update_one(
        {"_id": ObjectId(second)},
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
