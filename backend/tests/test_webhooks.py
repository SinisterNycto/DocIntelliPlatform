import base64
import json
from datetime import UTC, datetime

import pytest
from svix.webhooks import Webhook

from app.core.config import settings

SECRET = "whsec_" + base64.b64encode(b"test-webhook-secret-0123456789ab").decode()


@pytest.fixture(autouse=True)
def webhook_secret(monkeypatch):
    monkeypatch.setattr(settings, "CLERK_WEBHOOK_SECRET", SECRET)


def signed_headers(body: str, secret: str = SECRET) -> dict[str, str]:
    msg_id = "msg_test_1"
    now = datetime.now(tz=UTC)
    signature = Webhook(secret).sign(msg_id, now, body)
    return {
        "svix-id": msg_id,
        "svix-timestamp": str(int(now.timestamp())),
        "svix-signature": signature,
        "content-type": "application/json",
    }


async def seed(db):
    await db.projects.insert_many(
        [
            {"user_id": "user_a", "name": "a1"},
            {"user_id": "user_a", "name": "a2"},
            {"user_id": "user_b", "name": "b1"},
        ]
    )


async def test_user_deleted_webhook_cascades(client, db, celery_tasks):
    await seed(db)
    body = json.dumps({"type": "user.deleted", "data": {"id": "user_a"}})

    response = await client.post("/api/webhooks/clerk", content=body, headers=signed_headers(body))

    assert response.status_code == 200
    statuses = {p["name"]: p.get("status", "active") async for p in db.projects.find({})}
    assert statuses == {"a1": "deleting", "a2": "deleting", "b1": "active"}
    deleting = {str(p["_id"]) async for p in db.projects.find({"status": "deleting"})}
    assert sorted(celery_tasks.calls) == sorted(("delete_project", pid) for pid in deleting)


async def test_webhook_bad_signature_rejected(client, db, celery_tasks):
    await seed(db)
    body = json.dumps({"type": "user.deleted", "data": {"id": "user_a"}})
    wrong = "whsec_" + base64.b64encode(b"a-different-secret-0123456789abc").decode()

    response = await client.post(
        "/api/webhooks/clerk", content=body, headers=signed_headers(body, secret=wrong)
    )

    assert response.status_code == 400
    assert await db.projects.count_documents({"status": "deleting"}) == 0
    assert celery_tasks.calls == []


async def test_user_deleted_keeps_organization_projects_they_created(client, db, celery_tasks):
    await db.projects.insert_many(
        [
            {"user_id": "user_a", "name": "mine"},
            {"user_id": "user_a", "org_id": "org_1", "name": "ours"},
        ]
    )
    body = json.dumps({"type": "user.deleted", "data": {"id": "user_a"}})

    await client.post("/api/webhooks/clerk", content=body, headers=signed_headers(body))

    statuses = {p["name"]: p.get("status", "active") async for p in db.projects.find({})}
    assert statuses == {"mine": "deleting", "ours": "active"}


async def test_user_deleted_removes_their_conversations_in_organization_projects(
    client, db, celery_tasks
):
    project = await db.projects.insert_one({"user_id": "user_a", "org_id": "org_1", "name": "ours"})
    pid = str(project.inserted_id)
    mine = await db.threads.insert_one({"project_id": pid, "user_id": "user_a"})
    theirs = await db.threads.insert_one({"project_id": pid, "user_id": "user_b"})
    my_msgs = await db.messages.insert_many(
        [{"project_id": pid, "thread_id": str(mine.inserted_id)} for _ in range(2)]
    )
    their_msg = await db.messages.insert_one(
        {"project_id": pid, "thread_id": str(theirs.inserted_id)}
    )
    await db.query_traces.insert_many(
        [{"project_id": pid, "message_id": m} for m in my_msgs.inserted_ids]
        + [{"project_id": pid, "message_id": their_msg.inserted_id}]
    )
    body = json.dumps({"type": "user.deleted", "data": {"id": "user_a"}})

    response = await client.post("/api/webhooks/clerk", content=body, headers=signed_headers(body))

    assert response.status_code == 200
    assert (await db.projects.find_one({"_id": project.inserted_id}))["name"] == "ours"
    assert "status" not in await db.projects.find_one({"_id": project.inserted_id})
    assert [t["_id"] async for t in db.threads.find({})] == [theirs.inserted_id]
    assert [m["_id"] async for m in db.messages.find({})] == [their_msg.inserted_id]
    assert [t["message_id"] async for t in db.query_traces.find({})] == [their_msg.inserted_id]
    assert celery_tasks.calls == []


async def seed_orgs(db):
    await db.projects.insert_many(
        [
            {"user_id": "user_a", "org_id": "org_1", "name": "o1a"},
            {"user_id": "user_b", "org_id": "org_1", "name": "o1b"},
            {"user_id": "user_a", "org_id": "org_2", "name": "o2"},
            {"user_id": "user_a", "name": "personal"},
            {"user_id": "user_c", "org_id": None, "name": "personal-null"},
        ]
    )


async def test_organization_deleted_deletes_its_projects_only(client, db, celery_tasks):
    await seed_orgs(db)
    body = json.dumps({"type": "organization.deleted", "data": {"id": "org_1"}})

    response = await client.post("/api/webhooks/clerk", content=body, headers=signed_headers(body))

    assert response.status_code == 200
    statuses = {p["name"]: p.get("status", "active") async for p in db.projects.find({})}
    assert statuses == {
        "o1a": "deleting",
        "o1b": "deleting",
        "o2": "active",
        "personal": "active",
        "personal-null": "active",
    }
    deleting = {str(p["_id"]) async for p in db.projects.find({"status": "deleting"})}
    assert sorted(celery_tasks.calls) == sorted(("delete_project", pid) for pid in deleting)


@pytest.mark.parametrize("data", [{}, {"id": ""}, {"id": None}, None])
async def test_organization_deleted_without_an_id_deletes_nothing(client, db, celery_tasks, data):
    await seed_orgs(db)
    body = json.dumps({"type": "organization.deleted", "data": data})

    response = await client.post("/api/webhooks/clerk", content=body, headers=signed_headers(body))

    assert response.status_code == 200
    assert await db.projects.count_documents({"status": "deleting"}) == 0
    assert celery_tasks.calls == []


async def test_request_org_deletion_refuses_an_empty_org_id(db, celery_tasks):
    from app.services.projects import request_org_deletion

    await seed_orgs(db)

    for empty in ("", None):
        assert await request_org_deletion(db, empty) == 0
    assert await db.projects.count_documents({"status": "deleting"}) == 0
    assert celery_tasks.calls == []


@pytest.mark.parametrize(
    "data", [{}, {"id": ""}, {"id": "  "}, {"id": {"$ne": ""}}, {"id": ["a"]}, {"id": 5}]
)
async def test_user_deleted_with_an_id_that_is_not_a_string_deletes_nothing(
    client, db, celery_tasks, data
):
    await seed(db)
    body = json.dumps({"type": "user.deleted", "data": data})

    response = await client.post("/api/webhooks/clerk", content=body, headers=signed_headers(body))

    assert response.status_code == 200
    assert await db.projects.count_documents({"status": "deleting"}) == 0
    assert celery_tasks.calls == []


async def test_request_user_deletion_refuses_an_id_that_is_not_a_string(db, celery_tasks):
    from app.services.projects import request_user_deletion

    await seed(db)

    for bad in ("", "  ", None, {"$ne": ""}, ["user_a"], 5):
        assert await request_user_deletion(db, bad) == 0
    assert await db.projects.count_documents({"status": "deleting"}) == 0
    assert celery_tasks.calls == []
