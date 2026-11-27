import logging
from datetime import UTC, datetime

from bson import ObjectId
from redis.asyncio import Redis

from app.core.config import settings
from app.core.ratelimit import get_redis

PDF = b"%PDF-1.4\n"


THREADS: dict[str, str] = {}


async def make_project(db, user_id: str) -> str:
    """A project (no documents, so a chat answer is the short no-documents stream) and a thread."""
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": user_id, "name": "p"})
    now = datetime.now(UTC)
    thread = await db.threads.insert_one(
        {
            "project_id": str(oid),
            "user_id": user_id,
            "title": "t",
            "title_set": True,
            "created_at": now,
            "updated_at": now,
        }
    )
    THREADS[str(oid)] = str(thread.inserted_id)
    return str(oid)


async def chat(client, project_id):
    return await client.post(
        f"/api/threads/{THREADS[project_id]}/messages", json={"content": "hello"}
    )


async def test_chat_21st_request_429_with_retry_after(client, db, login):
    login("user_a")
    pid = await make_project(db, "user_a")

    statuses = [(await chat(client, pid)).status_code for _ in range(20)]
    blocked = await chat(client, pid)

    assert statuses == [200] * 20
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 60


async def test_limits_are_per_user(client, db, login):
    pid_a = await make_project(db, "user_a")
    pid_b = await make_project(db, "user_b")
    login("user_a")
    for _ in range(21):
        await chat(client, pid_a)

    login("user_b")
    response = await chat(client, pid_b)

    assert response.status_code == 200


async def test_url_and_upload_share_ingest_limit(client, db, login, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    login("user_a")
    pid = await make_project(db, "user_a")
    for i in range(10):
        response = await client.post(
            "/api/documents/url", json={"project_id": pid, "url": f"https://93.184.216.34/{i}"}
        )
        assert response.status_code == 200

    response = await client.post(
        f"/api/documents/upload?project_id={pid}", files={"file": ("a.pdf", PDF, "application/pdf")}
    )

    assert response.status_code == 429


async def test_project_quota_403(client, db, login, monkeypatch):
    monkeypatch.setattr(settings, "MAX_PROJECTS_PER_USER", 2)
    login("user_a")
    for name in ("one", "two"):
        assert (await client.post("/api/projects/", json={"name": name})).status_code == 200

    response = await client.post("/api/projects/", json={"name": "three"})

    assert response.status_code == 403
    assert response.json() == {"detail": "project limit reached"}
    assert await db.projects.count_documents({"user_id": "user_a"}) == 2


async def test_document_quota_403(client, db, login, monkeypatch, tmp_path, celery_tasks):
    monkeypatch.setattr(settings, "MAX_DOCUMENTS_PER_PROJECT", 1)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    login("user_a")
    pid = await make_project(db, "user_a")
    await db.documents.insert_one({"project_id": pid, "filename": "existing.pdf"})

    by_url = await client.post(
        "/api/documents/url", json={"project_id": pid, "url": "https://93.184.216.34/"}
    )
    by_upload = await client.post(
        f"/api/documents/upload?project_id={pid}", files={"file": ("a.pdf", PDF, "application/pdf")}
    )

    assert by_url.status_code == by_upload.status_code == 403
    assert by_url.json() == by_upload.json() == {"detail": "document limit reached"}
    assert await db.documents.count_documents({"project_id": pid}) == 1
    assert list(tmp_path.iterdir()) == []
    assert celery_tasks.calls == []


async def test_redis_down_fails_open(app, client, db, login, caplog):
    dead = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.5)
    app.dependency_overrides[get_redis] = lambda: dead
    login("user_a")
    pid = await make_project(db, "user_a")

    with caplog.at_level(logging.WARNING, logger="app.core.ratelimit"):
        response = await chat(client, pid)

    assert response.status_code == 200
    assert any("rate limiter unavailable" in r.getMessage() for r in caplog.records)
    await dead.aclose()
