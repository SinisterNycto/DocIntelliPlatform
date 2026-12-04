async def test_new_project_records_embedder(client, login):
    login("user_a")

    response = await client.post("/api/projects", json={"name": "docs"})

    assert response.json()["embedder_id"] == "sentence-transformers/all-MiniLM-L6-v2"


async def test_create_project_returns_id(client, login):
    login("user_a")

    response = await client.post("/api/projects", json={"name": "docs"})

    assert response.status_code == 201
    body = response.json()
    assert body["id"]
    assert "_id" not in body
    assert body["status"] == "active"
    assert body["description"] == ""


async def test_list_and_get_project_return_id(client, login):
    login("user_a")
    created = (await client.post("/api/projects", json={"name": "docs"})).json()

    listed = (await client.get("/api/projects")).json()
    fetched = (await client.get(f"/api/projects/{created['id']}")).json()

    assert [p["id"] for p in listed] == [created["id"]]
    assert fetched["id"] == created["id"]
    assert "_id" not in listed[0] and "_id" not in fetched


async def test_trailing_slash_is_not_the_route(client, login):
    login("user_a")

    assert (await client.get("/api/projects/")).status_code in (307, 404)


async def test_project_response_carries_org_id_and_can_manage(client, login):
    login("user_a")
    personal = (await client.post("/api/projects", json={"name": "mine"})).json()
    login("user_a", "org_1", "admin")
    shared = (await client.post("/api/projects", json={"name": "ours"})).json()

    assert personal["org_id"] is None and personal["can_manage"] is True
    assert shared["org_id"] == "org_1" and shared["can_manage"] is True


async def test_member_sees_can_manage_false_and_cannot_create(client, db, login):
    login("user_a", "org_1", "admin")
    created = (await client.post("/api/projects", json={"name": "ours"})).json()
    login("user_b", "org_1", "member")

    fetched = (await client.get(f"/api/projects/{created['id']}")).json()
    listed = (await client.get("/api/projects")).json()
    refused = await client.post("/api/projects", json={"name": "mine"})

    assert fetched["can_manage"] is False
    assert [p["can_manage"] for p in listed] == [False]
    assert refused.status_code == 403
    assert refused.json() == {"detail": "admins only"}
    assert await db.projects.count_documents({}) == 1


async def test_organization_project_stores_org_id_and_creator(client, db, login):
    login("user_a", "org_1", "admin")

    created = (await client.post("/api/projects", json={"name": "ours"})).json()

    stored = await db.projects.find_one({"name": "ours"})
    assert stored["org_id"] == "org_1" and stored["user_id"] == "user_a"
    assert str(stored["_id"]) == created["id"]


async def test_personal_project_stores_no_org_id(client, db, login):
    login("user_a")

    await client.post("/api/projects", json={"name": "mine"})

    assert "org_id" not in await db.projects.find_one({"name": "mine"})


async def test_project_quota_counts_per_workspace(client, db, login, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "MAX_PROJECTS_PER_USER", 2)
    login("user_a")
    for n in range(2):
        assert (await client.post("/api/projects", json={"name": f"p{n}"})).status_code == 201
    assert (await client.post("/api/projects", json={"name": "p2"})).status_code == 403

    login("user_a", "org_1", "admin")
    for n in range(2):
        assert (await client.post("/api/projects", json={"name": f"o{n}"})).status_code == 201
    assert (await client.post("/api/projects", json={"name": "o2"})).status_code == 403

    login("user_b", "org_1", "admin")  # the quota belongs to the workspace, not the creator
    assert (await client.post("/api/projects", json={"name": "o3"})).status_code == 403

    login("user_a", "org_2", "admin")
    assert (await client.post("/api/projects", json={"name": "other"})).status_code == 201


async def test_workspace_for_the_three_kinds_of_caller(client, login):
    login("user_a")
    assert (await client.get("/api/workspace")).json() == {
        "org_id": None,
        "can_manage": True,
        "hosted_mode": False,
    }

    login("user_a", "org_1", "admin")
    assert (await client.get("/api/workspace")).json() == {
        "org_id": "org_1",
        "can_manage": True,
        "hosted_mode": False,
    }

    login("user_a", "org_1", "member")
    assert (await client.get("/api/workspace")).json() == {
        "org_id": "org_1",
        "can_manage": False,
        "hosted_mode": False,
    }


async def test_organization_projects_are_indexed_by_org(db):
    info = await db.projects.index_information()

    assert any(
        [key for key, _ in spec["key"]] == ["org_id", "created_at"] for spec in info.values()
    )
