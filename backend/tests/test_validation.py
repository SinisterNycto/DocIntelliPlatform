import pytest
from bson import ObjectId


@pytest.fixture
async def own_project(db, login):
    login("user_a")
    project_id = ObjectId()
    await db.projects.insert_one({"_id": project_id, "user_id": "user_a", "name": "mine"})
    return str(project_id)


async def test_chat_content_too_long_422(client, own_project):
    response = await client.post(
        "/api/chat/", json={"project_id": own_project, "content": "x" * 4001}
    )
    assert response.status_code == 422


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
async def test_bad_project_name_422(client, db, login, name):
    login("user_a")
    response = await client.post("/api/projects/", json={"name": name})
    assert response.status_code == 422
    assert await db.projects.count_documents({}) == 0


async def test_unknown_field_422(client, db, login):
    login("user_a")
    response = await client.post("/api/projects/", json={"name": "ok", "user_id": "user_b"})
    assert response.status_code == 422
    assert await db.projects.count_documents({}) == 0


async def test_create_project_strips_name(client, login):
    login("user_a")
    response = await client.post("/api/projects/", json={"name": "  docs  "})
    assert response.status_code == 200
    assert response.json()["name"] == "docs"


async def test_non_objectid_project_404(client, login):
    login("user_a")
    response = await client.get("/api/projects/not-an-object-id")
    assert response.status_code == 404


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "http://127.0.0.1:8000/", "http://169.254.169.254/latest/meta-data"],
)
async def test_unsafe_ingest_url_422(client, db, own_project, celery_tasks, url):
    response = await client.post("/api/documents/url", json={"project_id": own_project, "url": url})
    assert response.status_code == 422
    assert await db.documents.count_documents({}) == 0
    celery_tasks.website.delay.assert_not_called()


async def test_public_ingest_url_accepted(client, db, own_project, celery_tasks):
    response = await client.post(
        "/api/documents/url", json={"project_id": own_project, "url": "https://93.184.216.34/docs"}
    )
    assert response.status_code == 200
    assert await db.documents.count_documents({"project_id": own_project}) == 1
    celery_tasks.website.delay.assert_called_once()
