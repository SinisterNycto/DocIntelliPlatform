"""Hosted mode: daily question caps per user and overall (UTC days), and the workspace flag."""

import logging
from contextlib import suppress
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from redis.asyncio import Redis

from app.core.config import settings
from app.core.hosted import HOSTED_LIMIT_MESSAGE, count_question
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
