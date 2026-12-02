"""Access tokens: format, storage, verification, the routes, the limit and cleanup on deletion."""

import json
import re
from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId

from app.core.config import settings
from app.core.workspace import Principal
from app.services.tokens import TokenIdentity, create_token, verify_token
from tests.test_webhooks import signed_headers

FORMAT = re.compile(r"^dik_[A-Za-z0-9_-]{8}_[A-Za-z0-9_-]{43}$")
PERSONAL = Principal("user_a")
ORG_ADMIN = Principal("user_a", "org_1", "admin")


@pytest.fixture
def clerk_key(monkeypatch):
    monkeypatch.setattr(settings, "CLERK_SECRET_KEY", "sk_test_not_a_real_key")


async def post(client, name="laptop", **extra):
    return await client.post("/api/tokens", json={"name": name, **extra})


async def audit_rows(db):
    return [r async for r in db.audit_log.find({}).sort("_id", 1)]


# --- creating -------------------------------------------------------------------------------


async def test_create_response_is_not_cacheable(client, login):
    login("user_a")

    response = await post(client)

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    # Listing carries no secret and keeps the default.
    assert "cache-control" not in (await client.get("/api/tokens")).headers


async def test_create_returns_the_token_once_in_the_documented_format(client, db, login):
    login("user_a")

    response = await post(client)

    assert response.status_code == 201
    body = response.json()
    assert FORMAT.match(body["token"])
    assert body["prefix"] == body["token"][4:12]
    assert body["name"] == "laptop"
    assert body["last_used_at"] is None
    expires = datetime.fromisoformat(body["expires_at"])
    created = datetime.fromisoformat(body["created_at"])
    assert expires - created == timedelta(days=90)
    listed = (await client.get("/api/tokens")).json()
    assert [t["id"] for t in listed] == [body["id"]]
    assert "token" not in listed[0]


@pytest.mark.parametrize("days", [30, 90, 365])
async def test_expiry_choices(client, login, days):
    login("user_a")

    body = (await post(client, expires_in_days=days)).json()

    delta = datetime.fromisoformat(body["expires_at"]) - datetime.fromisoformat(body["created_at"])
    assert delta == timedelta(days=days)


@pytest.mark.parametrize("extra", [{"expires_in_days": 7}, {"expires_in_days": None}])
async def test_other_expiries_are_rejected(client, login, extra):
    login("user_a")

    assert (await post(client, **extra)).status_code == 422


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
async def test_bad_names_are_rejected(client, login, name):
    login("user_a")

    assert (await post(client, name=name)).status_code == 422


async def test_unknown_fields_are_rejected(client, login):
    login("user_a")

    assert (await post(client, scopes=["write"])).status_code == 422


async def test_the_stored_row_holds_a_hash_and_prefix_and_nowhere_the_secret(client, db, login):
    login("user_a")
    token = (await post(client)).json()["token"]
    secret = token[13:]

    row = await db.api_tokens.find_one({})

    assert re.fullmatch(r"[0-9a-f]{64}", row["sha256_hash"])
    assert row["prefix"] == token[4:12]
    assert row["scopes"] == ["read"]
    assert row["user_id"] == "user_a" and row["org_id"] is None
    assert secret not in json.dumps(row, default=str)
    assert token not in json.dumps(row, default=str)
    dump = [r async for r in db.audit_log.find({})]
    assert secret not in json.dumps(dump, default=str)


async def test_prefix_is_unique(db):
    await db.api_tokens.insert_one({"prefix": "abcdefgh"})
    from pymongo.errors import DuplicateKeyError

    with pytest.raises(DuplicateKeyError):
        await db.api_tokens.insert_one({"prefix": "abcdefgh"})


# --- verifying ------------------------------------------------------------------------------


async def test_verify_accepts_the_right_token(db):
    token, row = await create_token(db, ORG_ADMIN, "ci", 30)

    identity = await verify_token(db, token)

    assert identity == TokenIdentity(token_id=str(row["_id"]), user_id="user_a", org_id="org_1")


async def test_verify_returns_a_personal_identity_without_an_org(db):
    token, row = await create_token(db, PERSONAL, "ci", 30)

    assert await verify_token(db, token) == TokenIdentity(str(row["_id"]), "user_a", None)


async def test_verify_records_last_use(db):
    token, row = await create_token(db, PERSONAL, "ci", 30)
    assert (await db.api_tokens.find_one({"_id": row["_id"]})).get("last_used_at") is None

    await verify_token(db, token)

    assert (await db.api_tokens.find_one({"_id": row["_id"]}))["last_used_at"] is not None


async def test_verify_rejects_a_wrong_secret(db):
    token, _ = await create_token(db, PERSONAL, "ci", 30)
    forged = token[:13] + ("A" if token[13] != "A" else "B") + token[14:]

    assert await verify_token(db, forged) is None


async def test_verify_rejects_an_unknown_prefix(db):
    await create_token(db, PERSONAL, "ci", 30)

    assert await verify_token(db, "dik_" + "a" * 8 + "_" + "b" * 43) is None


async def test_verify_rejects_an_expired_token(db):
    token, row = await create_token(db, PERSONAL, "ci", 30)
    await db.api_tokens.update_one(
        {"_id": row["_id"]}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)}}
    )

    assert await verify_token(db, token) is None


async def test_verify_rejects_a_revoked_token(db):
    token, row = await create_token(db, PERSONAL, "ci", 30)
    await db.api_tokens.update_one({"_id": row["_id"]}, {"$set": {"revoked_at": datetime.now(UTC)}})

    assert await verify_token(db, token) is None


@pytest.mark.parametrize(
    "presented",
    [
        "",
        "dik_",
        "not a token",
        "x" * 56,
        "Bearer dik_aaaaaaaa_" + "b" * 43,
        "dik_aaaaaaaa_" + "b" * 42,
        "dik_aaaaaaaa_" + "b" * 44,
        "dik_aaaaaaaa-" + "b" * 43,
        "dik_aaaa aaa_" + "b" * 43,
        "dik_" + "a" * 20_000,
    ],
)
async def test_verify_rejects_malformed_input(db, presented):
    await create_token(db, PERSONAL, "ci", 30)

    assert await verify_token(db, presented) is None


async def test_verify_ignores_the_eval_token(db, monkeypatch):
    monkeypatch.setattr(settings, "EVAL_AUTH_TOKEN", "e" * 40)

    assert await verify_token(db, "e" * 40) is None


async def test_prefix_and_secret_may_contain_underscores_and_dashes(db, monkeypatch):
    # token_urlsafe can emit "_" and "-": parsing is by fixed length, not by splitting on "_".
    parts = iter(["_a-_b_c-", "_-" * 21 + "_"])
    monkeypatch.setattr("app.services.tokens.secrets.token_urlsafe", lambda n: next(parts))

    token, _row = await create_token(db, PERSONAL, "ci", 30)

    assert FORMAT.match(token)
    assert await verify_token(db, token) is not None


async def test_generated_tokens_always_match_the_format(db):
    for i in range(25):
        token, _row = await create_token(db, Principal(f"user_{i}"), "ci", 30)
        assert FORMAT.match(token)
        assert await verify_token(db, token) is not None


# --- never usable for REST ------------------------------------------------------------------


async def test_a_token_is_not_a_rest_credential(client, app, login):
    from app.api.auth import get_principal

    login("user_a")
    token = (await post(client)).json()["token"]
    app.dependency_overrides.pop(get_principal)  # the real REST authentication from here on

    for path in ("/api/projects", "/api/tokens", "/api/workspace"):
        response = await client.get(path, headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, path
        assert response.json() == {"detail": "invalid or expired token"}


# --- the limit ------------------------------------------------------------------------------


async def test_the_eleventh_active_token_is_refused_but_another_workspace_still_allows_one(
    client, db, login, clerk_key
):
    login("user_a")
    for i in range(10):
        assert (await post(client, name=f"t{i}")).status_code == 201

    refused = await post(client, name="one-too-many")

    assert refused.status_code == 403
    assert refused.json()["detail"] == "token limit reached"
    login("user_a", "org_1", "member")
    assert (await post(client, name="org one")).status_code == 201
    login("user_b")
    assert (await post(client, name="someone else")).status_code == 201


async def test_revoked_and_expired_tokens_do_not_count(client, db, login):
    login("user_a")
    ids = [(await post(client, name=f"t{i}")).json()["id"] for i in range(10)]
    await client.delete(f"/api/tokens/{ids[0]}")
    await db.api_tokens.update_one(
        {"_id": ObjectId(ids[1])}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(days=1)}}
    )

    assert len((await client.get("/api/tokens")).json()) == 8
    assert (await post(client, name="a")).status_code == 201
    assert (await post(client, name="b")).status_code == 201
    assert (await post(client, name="c")).status_code == 403


# --- listing and revoking -------------------------------------------------------------------


async def test_list_shows_only_own_tokens_of_the_active_workspace(client, db, login, clerk_key):
    login("user_a")
    mine = (await post(client, name="mine")).json()["id"]
    login("user_a", "org_1", "member")
    in_org = (await post(client, name="in org")).json()["id"]
    login("user_b", "org_1", "member")
    await post(client, name="theirs")

    login("user_a")
    assert [t["id"] for t in (await client.get("/api/tokens")).json()] == [mine]
    login("user_a", "org_1", "member")
    assert [t["id"] for t in (await client.get("/api/tokens")).json()] == [in_org]


async def test_list_never_exposes_the_hash_or_the_token(client, login):
    login("user_a")
    await post(client)

    item = (await client.get("/api/tokens")).json()[0]

    assert set(item) == {"id", "name", "prefix", "created_at", "expires_at", "last_used_at"}


async def test_revoke_stops_the_token_and_returns_204(client, db, login):
    login("user_a")
    created = (await post(client)).json()

    response = await client.delete(f"/api/tokens/{created['id']}")

    assert response.status_code == 204
    assert await verify_token(db, created["token"]) is None
    assert (await client.get("/api/tokens")).json() == []
    assert (await db.api_tokens.find_one({"_id": ObjectId(created["id"])}))["revoked_at"]


async def test_revoking_again_is_a_404(client, login):
    login("user_a")
    token_id = (await post(client)).json()["id"]
    await client.delete(f"/api/tokens/{token_id}")

    assert (await client.delete(f"/api/tokens/{token_id}")).status_code == 404


async def test_a_foreign_or_malformed_id_is_a_404_and_the_token_survives(
    client, db, login, clerk_key
):
    login("user_a")
    personal = (await post(client)).json()
    login("user_a", "org_1", "member")
    in_org = (await post(client)).json()
    login("user_b")

    assert (await client.delete(f"/api/tokens/{personal['id']}")).status_code == 404
    assert (await client.delete(f"/api/tokens/{in_org['id']}")).status_code == 404
    assert (await client.delete("/api/tokens/not-an-id")).status_code == 404
    login("user_a")  # right user, other workspace
    assert (await client.delete(f"/api/tokens/{in_org['id']}")).status_code == 404
    assert await verify_token(db, personal["token"]) is not None
    assert await verify_token(db, in_org["token"]) is not None


async def test_routes_need_a_session(client):  # no login override: the real authentication
    for method, path in (("GET", "/api/tokens"), ("POST", "/api/tokens")):
        response = await client.request(method, path, json={"name": "x"})
        assert response.status_code == 401


# --- organization tokens ---------------------------------------------------------------------


async def test_an_organization_token_needs_the_clerk_secret_key(client, db, login, monkeypatch):
    monkeypatch.setattr(settings, "CLERK_SECRET_KEY", "")
    login("user_a", "org_1", "member")

    response = await post(client)

    assert response.status_code == 400
    assert response.json()["detail"] == "organization tokens need CLERK_SECRET_KEY to be set"
    assert await db.api_tokens.count_documents({}) == 0
    login("user_a")
    assert (await post(client)).status_code == 201


async def test_any_member_can_create_an_organization_token(client, db, login, clerk_key):
    login("user_a", "org_1", "member")

    token = (await post(client)).json()["token"]

    assert await verify_token(db, token) == TokenIdentity(
        (await db.api_tokens.find_one({}))["_id"].__str__(), "user_a", "org_1"
    )


# --- audit ----------------------------------------------------------------------------------


async def test_create_and_revoke_are_audited_by_name_never_by_token(client, db, login):
    login("user_a")
    created = (await post(client, name="my laptop")).json()
    await client.delete(f"/api/tokens/{created['id']}")

    rows = await audit_rows(db)

    assert [(r["action"], r["target_id"], r["label"], r["project_id"]) for r in rows] == [
        ("token.create", created["id"], "my laptop", None),
        ("token.revoke", created["id"], "my laptop", None),
    ]
    assert all(r["user_id"] == "user_a" and r["org_id"] is None for r in rows)
    assert created["token"] not in json.dumps(rows, default=str)
    assert created["token"][13:] not in json.dumps(rows, default=str)


async def test_organization_token_audit_entries_belong_to_the_organization(
    client, db, login, clerk_key
):
    login("user_a", "org_1", "member")
    created = (await post(client, name="ci")).json()

    assert (await audit_rows(db))[0]["org_id"] == "org_1"
    assert created["id"]


async def test_a_failed_create_writes_no_audit_entry(client, db, login):
    login("user_a")
    for i in range(10):
        await post(client, name=f"t{i}")
    before = len(await audit_rows(db))

    await post(client, name="refused")

    assert len(await audit_rows(db)) == before


# --- deletion webhooks -----------------------------------------------------------------------


async def seed_tokens(db):
    for who, name in (
        (Principal("user_a"), "a personal"),
        (Principal("user_a", "org_1", "member"), "a in org 1"),
        (Principal("user_a", "org_2", "member"), "a in org 2"),
        (Principal("user_b", "org_1", "member"), "b in org 1"),
        (Principal("user_b"), "b personal"),
    ):
        await create_token(db, who, name, 30)


async def names(db) -> set[str]:
    return {t["name"] async for t in db.api_tokens.find({})}


@pytest.fixture
def webhook_secret(monkeypatch):
    from tests.test_webhooks import SECRET

    monkeypatch.setattr(settings, "CLERK_WEBHOOK_SECRET", SECRET)


async def test_user_deleted_removes_all_of_their_tokens(client, db, celery_tasks, webhook_secret):
    await seed_tokens(db)
    body = json.dumps({"type": "user.deleted", "data": {"id": "user_a"}})

    response = await client.post("/api/webhooks/clerk", content=body, headers=signed_headers(body))

    assert response.status_code == 200
    assert await names(db) == {"b in org 1", "b personal"}


async def test_organization_deleted_removes_the_organizations_tokens(
    client, db, celery_tasks, webhook_secret
):
    await seed_tokens(db)
    body = json.dumps({"type": "organization.deleted", "data": {"id": "org_1"}})

    response = await client.post("/api/webhooks/clerk", content=body, headers=signed_headers(body))

    assert response.status_code == 200
    assert await names(db) == {"a personal", "a in org 2", "b personal"}


@pytest.mark.parametrize("empty", ["", None, "  "])
async def test_organization_deletion_without_an_id_keeps_every_token(db, celery_tasks, empty):
    from app.services.projects import request_org_deletion

    await seed_tokens(db)

    assert await request_org_deletion(db, empty) == 0

    assert len(await names(db)) == 5


async def test_user_deletion_without_an_id_keeps_every_token(db, celery_tasks):
    from app.services.projects import request_user_deletion

    await seed_tokens(db)

    assert await request_user_deletion(db, "") == 0

    assert len(await names(db)) == 5
