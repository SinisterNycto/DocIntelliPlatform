async def test_new_project_records_embedder(client, login):
    login("user_a")

    response = await client.post("/api/projects/", json={"name": "docs"})

    assert response.json()["embedder_id"] == "sentence-transformers/all-MiniLM-L6-v2"


async def test_create_project_returns_id(client, login):
    login("user_a")

    body = (await client.post("/api/projects/", json={"name": "docs"})).json()

    assert body["id"]
    assert "_id" not in body
    assert body["status"] == "active"
    assert body["description"] == ""


async def test_list_and_get_project_return_id(client, login):
    login("user_a")
    created = (await client.post("/api/projects/", json={"name": "docs"})).json()

    listed = (await client.get("/api/projects/")).json()
    fetched = (await client.get(f"/api/projects/{created['id']}")).json()

    assert [p["id"] for p in listed] == [created["id"]]
    assert fetched["id"] == created["id"]
    assert "_id" not in listed[0] and "_id" not in fetched
