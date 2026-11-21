import pytest
from bson import ObjectId

from app.rag import pipeline

HITS = [
    {
        "chunk_id": "c1",
        "text": "Retries are configured on the transport.",
        "score": 0.91,
        "source": {"label": "https://x.dev/a", "url": "https://x.dev/a", "page": None},
    },
    {
        "chunk_id": None,
        "text": "See chapter 3.",
        "score": 0.52,
        "source": {"label": "manual.pdf (page 3)", "url": None, "page": 3},
    },
]


class FakeSearchPipeline:
    def __init__(self, hits=HITS, error: Exception | None = None):
        self.hits = hits
        self.error = error
        self.calls = []

    async def search(self, project_id, query, top_k):
        self.calls.append((project_id, query, top_k))
        if self.error:
            raise self.error
        return self.hits


@pytest.fixture
def fake(monkeypatch):
    fake = FakeSearchPipeline()
    monkeypatch.setattr(pipeline, "get_rag_pipeline", lambda: fake)
    return fake


@pytest.fixture
async def project_id(db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_a", "name": "p"})
    return str(oid)


async def test_search_returns_ranked_hits(client, project_id, fake):
    response = await client.post(
        f"/api/projects/{project_id}/search", json={"query": "  how do retries work "}
    )

    assert response.status_code == 200
    results = response.json()["results"]
    assert [r["rank"] for r in results] == [1, 2]
    assert results[0]["text"] == HITS[0]["text"]
    assert results[0]["score"] == 0.91
    assert results[0]["chunk_id"] == "c1"
    assert results[1]["source"]["label"] == "manual.pdf (page 3)"
    assert fake.calls == [(project_id, "how do retries work", 10)]


async def test_search_foreign_project_404(client, db, login, fake):
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_b", "name": "theirs"})
    login("user_a")

    foreign = await client.post(f"/api/projects/{oid}/search", json={"query": "x"})
    missing = await client.post(f"/api/projects/{ObjectId()}/search", json={"query": "x"})

    assert foreign.status_code == 404
    assert foreign.content == missing.content
    assert fake.calls == []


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
async def test_search_validation(client, project_id, fake, body):
    response = await client.post(f"/api/projects/{project_id}/search", json=body)

    assert response.status_code == 422


async def test_search_rate_limited(client, project_id, fake):
    for _ in range(60):
        ok = await client.post(f"/api/projects/{project_id}/search", json={"query": "x"})
        assert ok.status_code == 200

    blocked = await client.post(f"/api/projects/{project_id}/search", json={"query": "x"})

    assert blocked.status_code == 429


async def test_search_timeout_504(client, project_id, monkeypatch):
    slow = FakeSearchPipeline(error=TimeoutError())
    monkeypatch.setattr(pipeline, "get_rag_pipeline", lambda: slow)

    response = await client.post(f"/api/projects/{project_id}/search", json={"query": "x"})

    assert response.status_code == 504
    assert response.json() == {"detail": "search timed out"}
