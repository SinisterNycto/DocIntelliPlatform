"""Hosted mode: daily question caps per user and overall (UTC days), the workspace flag, and the
per-person project and document limits."""

import logging
from contextlib import suppress
from datetime import UTC, datetime

import pytest
from bson import ObjectId
from fastapi import HTTPException
from redis.asyncio import Redis

from app.core.config import settings
from app.core.hosted import HOSTED_LIMIT_MESSAGE, count_question, documents_left
from app.core.ratelimit import get_redis
from tests.test_chat_stream import make_thread, send

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)


@pytest.fixture
def caps(monkeypatch):
    def _caps(per_user: int, overall: int) -> None:
        monkeypatch.setattr(settings, "HOSTED_QUESTIONS_PER_USER_PER_DAY", per_user)
        monkeypatch.setattr(settings, "HOSTED_QUESTIONS_PER_DAY", overall)

    return _caps


def test_hosted_defaults():
    assert settings.HOSTED_MODE is False
    assert settings.HOSTED_QUESTIONS_PER_USER_PER_DAY == 30
    assert settings.HOSTED_QUESTIONS_PER_DAY == 500
    assert settings.HOSTED_MAX_PROJECTS_PER_USER == 3
    assert settings.HOSTED_MAX_DOCUMENTS_PER_USER == 200


def test_limit_message_is_the_spec_copy():
    assert HOSTED_LIMIT_MESSAGE == (
        "Today's question limit for the hosted demo is reached. "
        "Try again tomorrow, or run DocIntelli yourself."
    )


async def test_user_cap(redis, caps):
    caps(per_user=2, overall=100)
    await count_question(redis, "u1", NOW)
    await count_question(redis, "u1", NOW)

    with pytest.raises(HTTPException) as e:
        await count_question(redis, "u1", NOW)

    assert e.value.status_code == 429
    assert e.value.detail == HOSTED_LIMIT_MESSAGE
    assert int(e.value.headers["Retry-After"]) == 14 * 3600


async def test_user_over_cap_does_not_use_global(redis, caps):
    caps(per_user=1, overall=3)
    for _ in range(5):
        with suppress(HTTPException):
            await count_question(redis, "u1", NOW)

    await count_question(redis, "u2", NOW)
    await count_question(redis, "u3", NOW)

    assert int(await redis.get("hosted:q:2026-12-05:all")) == 3


async def test_global_cap(redis, caps):
    caps(per_user=10, overall=2)
    await count_question(redis, "u1", NOW)
    await count_question(redis, "u2", NOW)

    with pytest.raises(HTTPException) as e:
        await count_question(redis, "u3", NOW)

    assert e.value.status_code == 429
    assert e.value.detail == HOSTED_LIMIT_MESSAGE
    assert int(e.value.headers["Retry-After"]) == 14 * 3600


async def test_keys_expire_an_hour_after_the_next_utc_midnight(redis, caps):
    caps(per_user=10, overall=10)
    await count_question(redis, "u1", NOW)

    expected = int(datetime(2026, 12, 6, 1, 0, tzinfo=UTC).timestamp())
    assert await redis.expiretime("hosted:q:2026-12-05:u:u1") == expected
    assert await redis.expiretime("hosted:q:2026-12-05:all") == expected


async def test_new_utc_day_resets(redis, caps):
    caps(per_user=1, overall=100)
    late = datetime(2026, 12, 5, 23, 59, 30, tzinfo=UTC)
    await count_question(redis, "u1", late)

    with pytest.raises(HTTPException) as e:
        await count_question(redis, "u1", late)
    assert int(e.value.headers["Retry-After"]) == 30

    next_day = datetime(2026, 12, 6, 0, 0, 1, tzinfo=UTC)
    await count_question(redis, "u1", next_day)


async def test_retry_after_is_at_least_one_second(redis, caps):
    caps(per_user=0, overall=100)
    just_before = datetime(2026, 12, 5, 23, 59, 59, 900000, tzinfo=UTC)

    with pytest.raises(HTTPException) as e:
        await count_question(redis, "u1", just_before)

    assert int(e.value.headers["Retry-After"]) == 1


async def test_send_message_capped_only_in_hosted_mode(
    client, db, login, services, caps, monkeypatch
):
    caps(per_user=2, overall=100)
    login("user_a")
    _, tid = await make_thread(db, services)

    monkeypatch.setattr(settings, "HOSTED_MODE", False)
    assert [(await send(client, tid)).status_code for _ in range(3)] == [200, 200, 200]

    monkeypatch.setattr(settings, "HOSTED_MODE", True)
    statuses = [(await send(client, tid)).status_code for _ in range(2)]
    blocked = await send(client, tid)

    assert statuses == [200, 200]
    assert blocked.status_code == 429
    assert blocked.headers["content-type"].startswith("application/json")
    assert blocked.json() == {"detail": HOSTED_LIMIT_MESSAGE}
    assert int(blocked.headers["Retry-After"]) >= 1


async def test_redis_down_allows(app, client, db, login, services, caps, monkeypatch, caplog):
    caps(per_user=0, overall=0)
    monkeypatch.setattr(settings, "HOSTED_MODE", True)
    dead = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.5)
    app.dependency_overrides[get_redis] = lambda: dead
    login("user_a")
    _, tid = await make_thread(db, services)

    with caplog.at_level(logging.WARNING, logger="app.core.hosted"):
        response = await send(client, tid)

    assert response.status_code == 200
    assert any("question cap unavailable" in r.getMessage() for r in caplog.records)
    await dead.aclose()


async def test_workspace_reports_hosted_mode(client, login, monkeypatch):
    login("user_a")
    assert (await client.get("/api/workspace")).json()["hosted_mode"] is False

    monkeypatch.setattr(settings, "HOSTED_MODE", True)
    assert (await client.get("/api/workspace")).json()["hosted_mode"] is True


# --- per-person project and document limits ---

PROJECT_LIMIT = "the hosted demo allows 3 projects per person"
DOCUMENT_LIMIT = "the hosted demo allows 200 documents per person"
PDF = b"%PDF-1.4\n% test document\n"
SITE = "https://93.184.216.34/docs/"  # an IP literal is "public" without a DNS lookup
SITEMAP = "https://93.184.216.34/sitemap.xml"
REPO = "https://github.com/acme/docs"


@pytest.fixture
def hosted(monkeypatch):
    monkeypatch.setattr(settings, "HOSTED_MODE", True)


@pytest.fixture
def upload_dir(tmp_path, monkeypatch):
    target = tmp_path / "uploads"
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(target))
    return target


async def add_project(db, user_id="user_a", org_id=None, status=None) -> str:
    row = {"_id": ObjectId(), "user_id": user_id, "name": "p"}
    if org_id is not None:
        row["org_id"] = org_id
    if status is not None:
        row["status"] = status
    await db.projects.insert_one(row)
    return str(row["_id"])


async def add_documents(db, project_id: str, n: int, status="ready") -> None:
    if n:
        await db.documents.insert_many(
            {"project_id": project_id, "uri": f"upload:{ObjectId()}.pdf", "status": status}
            for _ in range(n)
        )


async def test_fourth_project_is_refused_counting_organization_projects(client, db, login, hosted):
    await add_project(db, org_id="org_1")  # created by user_a in an organization
    await add_project(db, status="deleting")  # not counted
    await add_project(db, user_id="user_b")  # someone else's
    login("user_a")
    for n in range(2):
        assert (await client.post("/api/projects", json={"name": f"p{n}"})).status_code == 201

    response = await client.post("/api/projects", json={"name": "p3"})

    assert response.status_code == 403
    assert response.json() == {"detail": PROJECT_LIMIT}
    login("user_a", "org_2", "admin")  # any workspace
    assert (await client.post("/api/projects", json={"name": "o"})).status_code == 403


async def test_project_limit_number_comes_from_the_setting(client, login, hosted, monkeypatch):
    monkeypatch.setattr(settings, "HOSTED_MAX_PROJECTS_PER_USER", 1)
    login("user_a")
    assert (await client.post("/api/projects", json={"name": "p0"})).status_code == 201

    response = await client.post("/api/projects", json={"name": "p1"})

    assert response.json() == {"detail": "the hosted demo allows 1 projects per person"}


async def test_documents_left_counts_the_callers_projects_in_every_workspace(db):
    personal = await add_project(db)
    shared = await add_project(db, org_id="org_1")
    gone = await add_project(db, status="deleting")
    other = await add_project(db, user_id="user_b", org_id="org_1")
    await add_documents(db, personal, 5)
    await add_documents(db, shared, 7)
    await add_documents(db, shared, 3, status="deleting")  # on their way out
    await add_documents(db, gone, 11)
    await add_documents(db, other, 13)

    assert await documents_left(db, "user_a") == 200 - 12
    assert await documents_left(db, "user_c") == 200


async def test_documents_left_is_never_negative(db, monkeypatch):
    monkeypatch.setattr(settings, "HOSTED_MAX_DOCUMENTS_PER_USER", 2)
    await add_documents(db, await add_project(db), 3)

    assert await documents_left(db, "user_a") == 0


async def test_upload_with_no_documents_left_is_400(
    client, db, login, hosted, upload_dir, celery_tasks
):
    project_id = await add_project(db)
    await add_documents(db, await add_project(db, org_id="org_1"), 200)
    login("user_a")

    response = await client.post(
        f"/api/projects/{project_id}/uploads", files={"file": ("a.pdf", PDF, "application/pdf")}
    )

    assert response.status_code == 400
    assert response.json() == {"detail": DOCUMENT_LIMIT}
    assert celery_tasks.calls == []
    assert await db.documents.count_documents({"project_id": project_id}) == 0


async def test_reupload_of_a_known_document_with_no_documents_left_is_allowed(
    client, db, login, hosted, upload_dir, celery_tasks
):
    project_id = await add_project(db)
    login("user_a")
    upload = {"file": ("a.pdf", PDF, "application/pdf")}
    first = await client.post(f"/api/projects/{project_id}/uploads", files=upload)
    await add_documents(db, project_id, 199)

    again = await client.post(f"/api/projects/{project_id}/uploads", files=upload)

    assert first.status_code == 202 and again.status_code == 202
    assert again.json()["version"] == 2


async def create_source(client, project_id, **body):
    return await client.post(f"/api/projects/{project_id}/sources", json=body)


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"type": "git", "url": REPO, "max_files": 200}, "max_files"),
        ({"type": "sitemap", "url": SITEMAP, "max_pages": 200}, "max_pages"),
    ],
)
async def test_source_caps_are_cut_to_the_documents_left(
    client, db, login, hosted, celery_tasks, body, field
):
    project_id = await add_project(db)
    await add_documents(db, project_id, 170)
    login("user_a")

    response = await create_source(client, project_id, **body)

    assert response.status_code == 202
    assert response.json()["config"][field] == 30
    stored = await db.sources.find_one({"_id": ObjectId(response.json()["id"])})
    assert stored["config"][field] == 30


async def test_source_cap_below_the_documents_left_is_kept(client, db, login, hosted):
    project_id = await add_project(db)
    login("user_a")

    response = await create_source(client, project_id, type="git", url=REPO, max_files=20)

    assert response.json()["config"]["max_files"] == 20


async def test_single_url_source_needs_one_document_left(client, db, login, hosted, celery_tasks):
    project_id = await add_project(db)
    await add_documents(db, project_id, 199)
    login("user_a")

    response = await create_source(client, project_id, type="url", url=SITE)

    assert response.status_code == 202
    assert [call[0] for call in celery_tasks.calls] == ["sync_source"]


@pytest.mark.parametrize(
    "body",
    [
        {"type": "url", "url": SITE},
        {"type": "sitemap", "url": SITEMAP},
        {"type": "git", "url": REPO},
    ],
)
async def test_any_source_with_no_documents_left_is_400(
    client, db, login, hosted, celery_tasks, body
):
    project_id = await add_project(db)
    await add_documents(db, project_id, 200)
    login("user_a")

    response = await create_source(client, project_id, **body)

    assert response.status_code == 400
    assert response.json() == {"detail": DOCUMENT_LIMIT}
    assert not any(call[0] == "sync_source" for call in celery_tasks.calls)
    assert await db.sources.count_documents({}) == 0


async def test_no_project_or_document_limits_without_hosted_mode(
    client, db, login, upload_dir, celery_tasks
):
    project_id = await add_project(db)
    for _ in range(2):
        await add_project(db)
    await add_documents(db, await add_project(db, org_id="org_1"), 200)
    login("user_a")

    project = await client.post("/api/projects", json={"name": "p"})
    upload = await client.post(
        f"/api/projects/{project_id}/uploads", files={"file": ("a.pdf", PDF, "application/pdf")}
    )
    source = await create_source(client, project_id, type="git", url=REPO, max_files=200)

    assert project.status_code == 201
    assert upload.status_code == 202
    assert source.status_code == 202 and source.json()["config"]["max_files"] == 200
