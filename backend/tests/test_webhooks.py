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
