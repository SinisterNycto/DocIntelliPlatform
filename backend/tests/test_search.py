import pytest
from bson import ObjectId

from app.rag import retrieval
from tests.seed import seed_document


@pytest.fixture
async def project_id(db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_a", "name": "p"})
    return str(oid)


@pytest.fixture
async def docs(db, services, project_id):
    web = await seed_document(
        db,
        services,
        project_id,
        ["Retries are configured on the transport."],
        uri="https://x.dev/a",
    )
    await seed_document(
        db,
        services,
        project_id,
        [("See chapter 3 about retries.", 3)],
        kind="upload",
        uri="upload:manual.pdf",
        filename="manual.pdf",
    )
    return web


async def test_search_returns_ranked_hits(client, project_id, docs):
    response = await client.post(
        f"/api/projects/{project_id}/search", json={"query": "  how do retries work "}
    )

    assert response.status_code == 200
    results = response.json()["results"]
    assert [r["rank"] for r in results] == [1, 2]
    assert set(results[0]) == {"rank", "chunk_id", "text", "score", "source"}
    assert results[0]["score"] >= results[1]["score"]
    by_text = {r["text"]: r for r in results}
    web = by_text["Retries are configured on the transport."]
    assert web["chunk_id"] == f"{docs}:1:0"
    assert web["source"] == {"label": "https://x.dev/a", "url": "https://x.dev/a", "page": None}
    assert by_text["See chapter 3 about retries."]["source"]["label"] == "manual.pdf (page 3)"


async def test_search_respects_top_k(client, project_id, docs):
    response = await client.post(
        f"/api/projects/{project_id}/search", json={"query": "retries", "top_k": 1}
    )

    assert len(response.json()["results"]) == 1


async def test_search_foreign_project_404(client, db, login, services):
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_b", "name": "theirs"})
    await seed_document(db, services, str(oid), ["their secret text"])
    login("user_a")

    foreign = await client.post(f"/api/projects/{oid}/search", json={"query": "secret"})
    missing = await client.post(f"/api/projects/{ObjectId()}/search", json={"query": "x"})

    assert foreign.status_code == 404
    assert foreign.content == missing.content


@pytest.mark.parametrize(
    "body",
    [
        {"query": "x", "top_k": 0},
        {"query": "x", "top_k": 51},
        {"query": "   "},
        {"query": "x" * 1001},
        {"query": "x", "user_id": "someone"},
    ],
)
async def test_search_validation(client, project_id, body):
    response = await client.post(f"/api/projects/{project_id}/search", json=body)

    assert response.status_code == 422


async def test_search_rate_limited(client, project_id):
    for _ in range(60):
        ok = await client.post(f"/api/projects/{project_id}/search", json={"query": "x"})
        assert ok.status_code == 200

    blocked = await client.post(f"/api/projects/{project_id}/search", json={"query": "x"})

    assert blocked.status_code == 429


async def test_search_timeout_504(client, project_id, monkeypatch):
    async def times_out(*args, **kwargs):
        raise TimeoutError

    from app.api import projects

    monkeypatch.setattr(projects, "retrieve", times_out)

    response = await client.post(f"/api/projects/{project_id}/search", json={"query": "x"})

    assert response.status_code == 504
    assert response.json() == {"detail": "search timed out"}
    assert retrieval.SEARCH_TIMEOUT_S == 10.0


async def test_search_on_a_project_indexed_with_another_embedder_is_409(client, db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one(
        {"_id": oid, "user_id": "user_a", "name": "p", "embedder_id": "BAAI/bge-small-en-v1.5"}
    )

    response = await client.post(f"/api/projects/{oid}/search", json={"query": "retries"})

    assert response.status_code == 409
    assert "new project" in response.json()["detail"]


async def test_search_on_a_project_with_the_current_embedder_works(client, db, login, services):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one(
        {"_id": oid, "user_id": "user_a", "name": "p", "embedder_id": services.embedder.id}
    )

    response = await client.post(f"/api/projects/{oid}/search", json={"query": "retries"})

    assert response.status_code == 200


async def test_search_on_a_project_without_embedder_id_is_not_guarded(client, project_id):
    response = await client.post(f"/api/projects/{project_id}/search", json={"query": "retries"})

    assert response.status_code == 200
