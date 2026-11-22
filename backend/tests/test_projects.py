from bson import ObjectId


async def test_delete_project_removes_documents_and_messages(client, db, login, vectors):
    login("user_a")
    project_id = ObjectId()
    pid = str(project_id)
    await db.projects.insert_one({"_id": project_id, "user_id": "user_a", "name": "p"})
    await db.documents.insert_many([{"project_id": pid, "filename": f"d{i}"} for i in range(2)])
    await db.messages.insert_many([{"project_id": pid, "content": f"m{i}"} for i in range(3)])
    await db.documents.insert_one({"project_id": "other", "filename": "keep"})

    response = await client.delete(f"/api/projects/{pid}")

    assert response.status_code == 200
    assert await db.projects.count_documents({"_id": project_id}) == 0
    assert await db.documents.count_documents({"project_id": pid}) == 0
    assert await db.messages.count_documents({"project_id": pid}) == 0
    assert await db.documents.count_documents({"project_id": "other"}) == 1
    vectors.delete_namespace.assert_called_once_with(pid)


async def test_new_project_records_embedder(client, login):
    login("user_a")

    response = await client.post("/api/projects/", json={"name": "docs"})

    assert response.json()["embedder_id"] == "sentence-transformers/all-MiniLM-L6-v2"
