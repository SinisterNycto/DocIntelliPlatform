import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app

PROD = {
    "ENV": "production",
    "CLERK_ISSUER_URL": "https://clerk.example.com",
    "CLERK_AUTHORIZED_PARTIES": "https://app.example.com",
    "CORS_ORIGINS": "https://app.example.com",
    "CLERK_WEBHOOK_SECRET": "whsec_dGVzdA==",
}


async def test_security_headers_present(client):
    response = await client.get("/")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert len(response.headers["x-request-id"]) >= 16


async def test_unhandled_error_is_generic(app):
    async def boom():
        raise RuntimeError("secret internals")

    app.add_api_route("/boom", boom)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        response = await c.get("/boom")

    assert response.status_code == 500
    assert "secret" not in response.text
    body = response.json()
    assert body["detail"] == "internal server error"
    assert body["request_id"] == response.headers["x-request-id"]
    assert response.headers["x-content-type-options"] == "nosniff"


async def _boom_with_origin(app, origin: str) -> httpx.Response:
    async def boom():
        raise RuntimeError("secret internals")

    app.add_api_route("/boom", boom)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        return await c.get("/boom", headers={"Origin": origin})


async def test_unhandled_error_carries_cors_headers_for_allowed_origin(app):
    response = await _boom_with_origin(app, "http://localhost:5173")

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "X-Request-ID" in response.headers["access-control-expose-headers"]
    assert "Retry-After" in response.headers["access-control-expose-headers"]
    assert "origin" in response.headers["vary"].lower()


async def test_unhandled_error_has_no_cors_headers_for_unknown_origin(app):
    response = await _boom_with_origin(app, "https://evil.example")

    assert response.status_code == 500
    assert "access-control-allow-origin" not in response.headers
    assert "access-control-expose-headers" not in response.headers


async def test_unhandled_error_cors_follows_the_apps_own_origins():
    app = create_app(Settings(_env_file=None, **PROD))

    allowed = await _boom_with_origin(app, "https://app.example.com")
    dev = await _boom_with_origin(app, "http://localhost:5173")

    assert allowed.headers["access-control-allow-origin"] == "https://app.example.com"
    assert "access-control-allow-origin" not in dev.headers


async def test_cors_rejects_unknown_origin(client):
    response = await client.options(
        "/api/projects",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in response.headers


async def test_cors_allows_dev_origin(client):
    response = await client.options(
        "/api/projects",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


@pytest.mark.parametrize(
    "missing",
    ["CLERK_ISSUER_URL", "CLERK_AUTHORIZED_PARTIES", "CORS_ORIGINS", "CLERK_WEBHOOK_SECRET"],
)
def test_production_requires_auth_config(missing):
    with pytest.raises(ValidationError, match=missing):
        Settings(_env_file=None, **{**PROD, missing: ""})


async def test_production_hides_docs():
    app = create_app(Settings(_env_file=None, **PROD))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        assert (await c.get("/docs")).status_code == 404
        assert (await c.get("/openapi.json")).status_code == 404


async def test_development_serves_docs(client):
    assert (await client.get("/docs")).status_code == 200
