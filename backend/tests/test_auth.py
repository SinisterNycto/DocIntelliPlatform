import base64
import hashlib
import hmac
import json
import time
from datetime import UTC, datetime

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from app.api.auth import JWKSCache, get_jwks_cache

ISSUER = "https://clerk.test"
AZP = "http://localhost:5173"
INVALID = {"detail": "invalid or expired token"}


def make_key(kid: str):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = RSAAlgorithm.to_jwk(private.public_key(), as_dict=True)
    jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return private, jwk


@pytest.fixture(scope="module")
def key_a():
    return make_key("kid-a")


@pytest.fixture(scope="module")
def key_b():
    return make_key("kid-b")


class FakeJWKS:
    """Stands in for Clerk's JWKS endpoint; responses are served in order."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0

    async def __call__(self):
        response = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        if isinstance(response, Exception):
            raise response
        return {"keys": response}


@pytest.fixture
def use_jwks(app):
    def _use(fake: FakeJWKS) -> FakeJWKS:
        cache = JWKSCache(fetch=fake)
        app.dependency_overrides[get_jwks_cache] = lambda: cache
        return fake

    return _use


def token(private, kid, **overrides):
    now = int(time.time())
    claims = {"sub": "user_123", "iss": ISSUER, "azp": AZP, "iat": now, "exp": now + 300}
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, private, algorithm="RS256", headers={"kid": kid})


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unsigned_parts(header: dict) -> str:
    now = int(time.time())
    payload = {"sub": "attacker", "iss": ISSUER, "azp": AZP, "iat": now, "exp": now + 300}
    return f"{b64(json.dumps(header).encode())}.{b64(json.dumps(payload).encode())}"


async def get_projects(client, bearer: str):
    return await client.get("/api/projects", headers={"Authorization": f"Bearer {bearer}"})


async def test_valid_token_returns_sub(client, db, use_jwks, key_a):
    use_jwks(FakeJWKS([key_a[1]]))
    now = datetime.now(UTC)
    await db.projects.insert_one({"user_id": "user_123", "name": "mine", "created_at": now})
    await db.projects.insert_one({"user_id": "someone_else", "name": "theirs", "created_at": now})

    response = await get_projects(client, token(key_a[0], "kid-a"))

    assert response.status_code == 200
    assert [p["name"] for p in response.json()] == ["mine"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": int(time.time()) - 60, "iat": int(time.time()) - 400},
        {"iss": "https://evil.example"},
        {"sub": None},
        {"sub": ""},
        {"azp": "https://evil.example"},
        {"azp": None},
    ],
    ids=["expired", "wrong_issuer", "missing_sub", "empty_sub", "azp_not_allowed", "azp_missing"],
)
async def test_bad_claims_401(client, use_jwks, key_a, overrides):
    use_jwks(FakeJWKS([key_a[1]]))

    response = await get_projects(client, token(key_a[0], "kid-a", **overrides))

    assert response.status_code == 401
    assert response.json() == INVALID


async def test_missing_bearer_401(client, use_jwks, key_a):
    use_jwks(FakeJWKS([key_a[1]]))

    response = await client.get("/api/projects")

    assert response.status_code == 401
    assert response.json() == INVALID


async def test_alg_none_401(client, use_jwks, key_a):
    use_jwks(FakeJWKS([key_a[1]]))
    forged = unsigned_parts({"alg": "none", "typ": "JWT", "kid": "kid-a"}) + "."

    response = await get_projects(client, forged)

    assert response.status_code == 401
    assert response.json() == INVALID


async def test_hs256_with_public_key_401(client, use_jwks, key_a):
    """Algorithm confusion: an HMAC token signed with the RSA public key as the secret."""
    use_jwks(FakeJWKS([key_a[1]]))
    pem = (
        key_a[0]
        .public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    signing_input = unsigned_parts({"alg": "HS256", "typ": "JWT", "kid": "kid-a"})
    signature = hmac.new(pem, signing_input.encode(), hashlib.sha256).digest()

    response = await get_projects(client, f"{signing_input}.{b64(signature)}")

    assert response.status_code == 401
    assert response.json() == INVALID


async def test_key_rotation_refetches_once(client, use_jwks, key_a, key_b):
    fake = use_jwks(FakeJWKS([key_a[1]], [key_a[1], key_b[1]]))
    assert (await get_projects(client, token(key_a[0], "kid-a"))).status_code == 200

    response = await get_projects(client, token(key_b[0], "kid-b"))

    assert response.status_code == 200
    assert fake.calls == 2


async def test_unknown_kid_refetch_throttled(client, use_jwks, key_a, key_b):
    fake = use_jwks(FakeJWKS([key_a[1]]))
    assert (await get_projects(client, token(key_a[0], "kid-a"))).status_code == 200

    first = await get_projects(client, token(key_b[0], "kid-b"))
    second = await get_projects(client, token(key_b[0], "kid-b"))

    assert first.status_code == second.status_code == 401
    assert first.json() == second.json() == INVALID
    assert fake.calls == 2


async def test_jwks_down_503_then_recovers(client, use_jwks, key_a):
    use_jwks(FakeJWKS(ConnectionError("clerk down"), [key_a[1]]))
    bearer = token(key_a[0], "kid-a")

    down = await get_projects(client, bearer)
    recovered = await get_projects(client, bearer)

    assert down.status_code == 503
    assert down.json() == {"detail": "auth provider unavailable"}
    assert recovered.status_code == 200


async def test_development_defaults_authorized_parties_to_dev_origins(
    client, use_jwks, key_a, monkeypatch
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "CLERK_AUTHORIZED_PARTIES", [])
    use_jwks(FakeJWKS([key_a[1]]))

    allowed = await get_projects(client, token(key_a[0], "kid-a", azp="http://localhost:5173"))
    foreign = await get_projects(client, token(key_a[0], "kid-a", azp="https://evil.example"))

    assert allowed.status_code == 200
    assert foreign.status_code == 401


EVAL_TOKEN = "e" * 40


@pytest.fixture
def eval_token(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "EVAL_AUTH_TOKEN", EVAL_TOKEN)
    monkeypatch.setattr(settings, "ENV", "development")
    return EVAL_TOKEN


async def test_eval_token_accepted_in_development(client, db, use_jwks, eval_token):
    use_jwks(FakeJWKS([]))
    headers = {"Authorization": f"Bearer {eval_token}"}

    listed = await client.get("/api/projects", headers=headers)
    created = await client.post("/api/projects", json={"name": "eval"}, headers=headers)

    assert listed.status_code == 200
    assert created.status_code == 201
    stored = await db.projects.find_one({"name": "eval"})
    assert stored["user_id"] == "eval-user"


async def test_wrong_eval_token_is_401(client, use_jwks, eval_token):
    use_jwks(FakeJWKS([]))

    response = await get_projects(client, "f" * 40)

    assert response.status_code == 401
    assert response.json() == INVALID


async def test_eval_token_ignored_in_production(client, use_jwks, eval_token, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ENV", "production")
    use_jwks(FakeJWKS([]))

    response = await get_projects(client, eval_token)

    assert response.status_code == 401


def test_production_config_rejects_eval_token():
    from pydantic import ValidationError

    from app.core.config import Settings

    prod = {
        "ENV": "production",
        "CLERK_ISSUER_URL": "https://clerk.example.com",
        "CLERK_AUTHORIZED_PARTIES": "https://app.example.com",
        "CORS_ORIGINS": "https://app.example.com",
        "CLERK_WEBHOOK_SECRET": "whsec_dGVzdA==",
    }
    with pytest.raises(ValidationError, match="EVAL_AUTH_TOKEN"):
        Settings(_env_file=None, **prod, EVAL_AUTH_TOKEN="x" * 40)


def test_short_eval_token_rejected():
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError, match="EVAL_AUTH_TOKEN"):
        Settings(_env_file=None, EVAL_AUTH_TOKEN="short")


async def principal_for(client, use_jwks, key, **claims):
    use_jwks(FakeJWKS([key[1]]))
    response = await client.get(
        "/api/workspace",
        headers={"Authorization": f"Bearer {token(key[0], 'kid-a', **claims)}"},
    )
    return response


async def test_token_without_org_claim_is_personal(client, use_jwks, key_a):
    response = await principal_for(client, use_jwks, key_a)

    assert response.status_code == 200
    assert response.json() == {"org_id": None, "can_manage": True, "hosted_mode": False}


async def test_org_claim_admin(client, use_jwks, key_a):
    response = await principal_for(client, use_jwks, key_a, o={"id": "org_1", "rol": "admin"})

    assert response.json() == {"org_id": "org_1", "can_manage": True, "hosted_mode": False}


async def test_org_claim_member(client, use_jwks, key_a):
    response = await principal_for(client, use_jwks, key_a, o={"id": "org_1", "rol": "member"})

    assert response.json() == {"org_id": "org_1", "can_manage": False, "hosted_mode": False}


async def test_get_principal_values(key_a):
    from fastapi.security import HTTPAuthorizationCredentials

    from app.api.auth import get_principal

    cache = JWKSCache(fetch=FakeJWKS([key_a[1]]))

    def creds(**claims):
        bearer = token(key_a[0], "kid-a", **claims)
        return HTTPAuthorizationCredentials(scheme="Bearer", credentials=bearer)

    personal = await get_principal(creds(sub="user_a"), cache)
    admin = await get_principal(creds(sub="user_a", o={"id": "org_1", "rol": "admin"}), cache)

    assert (personal.user_id, personal.org_id, personal.org_role) == ("user_a", None, None)
    assert (admin.user_id, admin.org_id, admin.org_role) == ("user_a", "org_1", "admin")


@pytest.mark.parametrize(
    "claim",
    [
        "org_1",
        {},
        {"id": ""},
        {"id": "org_1"},
        {"id": "org_1", "rol": ""},
        {"id": 5, "rol": "admin"},
        None,
        [],
    ],
    ids=["string", "empty", "empty_id", "no_rol", "empty_rol", "int_id", "null", "list"],
)
async def test_malformed_org_claim_is_401(client, use_jwks, key_a, claim):
    use_jwks(FakeJWKS([key_a[1]]))
    # `token` drops None claims, so build the malformed one by hand.
    now = int(time.time())
    claims = {"sub": "u", "iss": ISSUER, "azp": AZP, "iat": now, "exp": now + 300, "o": claim}
    bearer = jwt.encode(claims, key_a[0], algorithm="RS256", headers={"kid": "kid-a"})

    response = await client.get("/api/workspace", headers={"Authorization": f"Bearer {bearer}"})

    assert response.status_code == 401
    assert response.json() == INVALID


async def test_eval_token_is_a_personal_workspace(client, use_jwks, eval_token):
    use_jwks(FakeJWKS([]))

    response = await client.get("/api/workspace", headers={"Authorization": f"Bearer {eval_token}"})

    assert response.json() == {"org_id": None, "can_manage": True, "hosted_mode": False}
