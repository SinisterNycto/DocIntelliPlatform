from datetime import UTC, datetime

import pytest
from bson import ObjectId


@pytest.fixture
async def own_project(db, login):
    login("user_a")
    project_id = ObjectId()
    await db.projects.insert_one({"_id": project_id, "user_id": "user_a", "name": "mine"})
    return str(project_id)


@pytest.mark.parametrize("content", ["x" * 4001, "", "   "])
async def test_message_content_bad_length_422(client, db, own_project, content):
    now = datetime.now(UTC)
    thread = await db.threads.insert_one(
        {
            "project_id": own_project,
            "user_id": "user_a",
            "title": "t",
            "title_set": True,
            "created_at": now,
            "updated_at": now,
        }
    )

    response = await client.post(
        f"/api/threads/{thread.inserted_id}/messages", json={"content": content}
    )

    assert response.status_code == 422
    assert await db.messages.count_documents({}) == 0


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
