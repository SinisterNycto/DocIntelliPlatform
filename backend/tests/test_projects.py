async def test_new_project_records_embedder(client, login):
    login("user_a")

    response = await client.post("/api/projects/", json={"name": "docs"})

    assert response.json()["embedder_id"] == "sentence-transformers/all-MiniLM-L6-v2"
