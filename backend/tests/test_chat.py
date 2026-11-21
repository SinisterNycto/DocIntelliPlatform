import pytest
from bson import ObjectId

from app.rag import pipeline

SOURCES = [{"label": "guide.pdf (page 2)", "url": None, "page": 2}]


class FakePipeline:
    async def answer_question(self, project_id, question, chat_history=None):
        return {"answer": "Plain answer.", "sources": SOURCES}


@pytest.fixture
async def project_id(db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_a", "name": "p"})
    return str(oid)


async def test_chat_stores_structured_sources(client, db, project_id, monkeypatch):
    monkeypatch.setattr(pipeline, "get_rag_pipeline", lambda: FakePipeline())

    response = await client.post("/api/chat/", json={"project_id": project_id, "content": "q"})

    assert response.status_code == 200
    assert response.json()["content"] == "Plain answer."
    assert response.json()["sources"] == SOURCES
    stored = await db.messages.find_one({"role": "assistant"})
    assert stored["sources"] == SOURCES


async def test_v1_messages_still_load(client, db, project_id):
    await db.messages.insert_one(
        {
            "project_id": project_id,
            "role": "assistant",
            "content": "Answer\n\n* <span style='color: gray'>Source:</span> a.pdf\n",
            "sources": [{"name": "a.pdf"}],
        }
    )

    response = await client.get(f"/api/chat/project/{project_id}")

    assert response.status_code == 200
    assert response.json()[0]["sources"] == [{"name": "a.pdf"}]


CONTEXTS = [{"text": "Chunk given to the model.", "source": SOURCES[0]}]


class FakePipelineWithContexts:
    async def answer_question(self, project_id, question, chat_history=None):
        return {"answer": "Plain answer.", "sources": SOURCES, "contexts": CONTEXTS}


async def test_chat_reply_includes_contexts(client, db, project_id, monkeypatch):
    monkeypatch.setattr(pipeline, "get_rag_pipeline", lambda: FakePipelineWithContexts())

    response = await client.post("/api/chat/", json={"project_id": project_id, "content": "q"})

    assert response.status_code == 200
    assert response.json()["contexts"] == CONTEXTS
    stored = await db.messages.find_one({"role": "assistant"})
    assert "contexts" not in stored


async def test_clear_chat_history(client, db, project_id):
    other = str(ObjectId())
    await db.messages.insert_many(
        [
            {"project_id": project_id, "role": "user", "content": "a"},
            {"project_id": project_id, "role": "assistant", "content": "b"},
            {"project_id": other, "role": "user", "content": "c"},
        ]
    )

    response = await client.delete(f"/api/chat/project/{project_id}")

    assert response.status_code == 200
    assert response.json() == {"deleted": 2}
    assert await db.messages.count_documents({"project_id": project_id}) == 0
    assert await db.messages.count_documents({"project_id": other}) == 1


async def test_clear_chat_foreign_project_404(client, db, login):
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_b", "name": "theirs"})
    await db.messages.insert_one({"project_id": str(oid), "role": "user", "content": "x"})
    login("user_a")

    response = await client.delete(f"/api/chat/project/{oid}")

    assert response.status_code == 404
    assert await db.messages.count_documents({"project_id": str(oid)}) == 1
