import pytest
from bson import ObjectId

from tests.fakes.llm import ScriptedLLM
from tests.seed import seed_document

SOURCES = [{"label": "guide.pdf (page 2)", "url": None, "page": 2}]


@pytest.fixture
async def project_id(db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_a", "name": "p"})
    return str(oid)


@pytest.fixture
async def guide(db, services, project_id):
    await seed_document(
        db,
        services,
        project_id,
        [("Chunk given to the model.", 2)],
        kind="upload",
        uri="upload:guide.pdf",
        filename="guide.pdf",
    )
    services.llm = ScriptedLLM(lambda messages: "Plain answer [1].")


async def test_chat_stores_structured_sources(client, db, project_id, guide):
    response = await client.post("/api/chat/", json={"project_id": project_id, "content": "q"})

    assert response.status_code == 200
    assert response.json()["content"] == "Plain answer [1]."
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


async def test_chat_reply_includes_contexts(client, db, project_id, guide):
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


async def test_chat_on_a_project_indexed_with_another_embedder_is_409(client, db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one(
        {"_id": oid, "user_id": "user_a", "name": "p", "embedder_id": "BAAI/bge-small-en-v1.5"}
    )

    response = await client.post("/api/chat/", json={"project_id": str(oid), "content": "q"})

    assert response.status_code == 409
    assert "new project" in response.json()["detail"]
    assert await db.messages.count_documents({}) == 0  # the question was not stored


async def test_first_question_makes_one_llm_call_and_appears_once(
    client, project_id, guide, services
):
    response = await client.post(
        "/api/chat/", json={"project_id": project_id, "content": "q-first"}
    )

    assert response.status_code == 200
    assert len(services.llm.calls) == 1  # no condensation for a first question
    prompt = services.llm.calls[0]
    assert [m.content for m in prompt if m.role == "user"] == ["q-first"]


async def test_follow_up_sees_history_without_its_own_question(client, project_id, guide, services):
    await client.post("/api/chat/", json={"project_id": project_id, "content": "q-first"})
    services.llm.calls.clear()

    await client.post("/api/chat/", json={"project_id": project_id, "content": "q-second"})

    assert len(services.llm.calls) == 2  # condensation, then the answer
    final = services.llm.calls[-1]
    assert [m.content for m in final if m.role == "user"] == ["q-first", "q-second"]
    condense_prompt = services.llm.calls[0][0].content
    assert condense_prompt.count("q-second") == 1  # only as the follow up, not in the history


async def test_chat_persists_citations_and_grounded(client, db, project_id, guide):
    response = await client.post("/api/chat/", json={"project_id": project_id, "content": "q"})

    body = response.json()
    assert body["grounded"] is True
    assert [(c["n"], c["label"], c["page"]) for c in body["citations"]] == [
        (1, "guide.pdf (page 2)", 2)
    ]
    stored = await db.messages.find_one({"role": "assistant"})
    assert stored["grounded"] is True and stored["citations"] == body["citations"]


async def test_v1_messages_load_without_citations(client, db, project_id):
    await db.messages.insert_one({"project_id": project_id, "role": "assistant", "content": "old"})

    response = await client.get(f"/api/chat/project/{project_id}")

    assert response.json()[0]["citations"] == [] and response.json()[0]["grounded"] is None
