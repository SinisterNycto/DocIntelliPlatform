import pytest
from bson import ObjectId

from tests.seed import seed_document


@pytest.fixture
async def project_id(db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_a", "name": "p"})
    return str(oid)


async def test_delete_document_api_hides_immediately(
    client, db, services, project_id, celery_tasks
):
    doc_id = await seed_document(db, services, project_id, ["Retries live on the transport."])

    response = await client.delete(f"/api/documents/{doc_id}")
    search = await client.post(f"/api/projects/{project_id}/search", json={"query": "retries"})

    assert response.status_code == 202
    assert response.json() == {"status": "accepted", "message": "document deletion started"}
    assert (await db.documents.find_one({"_id": ObjectId(doc_id)}))["status"] == "deleting"
    assert celery_tasks.calls == [("delete_document", doc_id)]
    assert search.json()["results"] == []


async def test_delete_project_api_202_and_404_after(client, db, services, project_id, celery_tasks):
    doc_id = await seed_document(db, services, project_id, ["text"])

    response = await client.delete(f"/api/projects/{project_id}")
    after = await client.get(f"/api/projects/{project_id}")
    listed = await client.get("/api/projects/")

    assert response.status_code == 202
    assert after.status_code == 404
    assert listed.json() == []
    assert celery_tasks.calls == [("delete_project", project_id)]
    assert (await db.documents.find_one({"_id": ObjectId(doc_id)}))["status"] == "deleting"


async def test_deleting_project_not_counted_in_quota(client, db, login, monkeypatch):
    from app.core.config import settings

    login("user_a")
    monkeypatch.setattr(settings, "MAX_PROJECTS_PER_USER", 1)
    await db.projects.insert_one({"user_id": "user_a", "name": "old", "status": "deleting"})

    response = await client.post("/api/projects/", json={"name": "new"})

    assert response.status_code == 200
