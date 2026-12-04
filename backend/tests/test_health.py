"""The public health check, model warm-up at start-up, and the missing MCP hosts warning."""

import logging

from app.container import warm_up
from app.core.config import Settings
from app.main import create_app, mcp_hosts_warning
from tests.fakes.reranker import RecordingReranker

PROD = {
    "ENV": "production",
    "CLERK_ISSUER_URL": "https://clerk.example.com",
    "CLERK_AUTHORIZED_PARTIES": "https://app.example.com",
    "CORS_ORIGINS": "https://app.example.com",
    "CLERK_WEBHOOK_SECRET": "whsec_dGVzdA==",
}


async def test_health_needs_no_auth(client):
    r = await client.get("/api/health")

    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_health_is_in_the_schema():
    schema = create_app(Settings(ENV="development")).openapi()

    assert schema["paths"]["/api/health"]["get"]["operationId"] == "get_health"


def test_warm_up_loads_embedder_and_reranker(services):
    services.reranker = RecordingReranker()

    warm_up(services)

    assert services.embedder.queries == ["warm up"]
    assert services.reranker.calls == 1


def test_warm_up_without_reranker(services):
    services.reranker = None

    warm_up(services)  # no error

    assert services.embedder.queries == ["warm up"]


async def test_the_lifespan_warms_up_the_models_when_enabled(monkeypatch, app, services):
    import app.main as main

    services.reranker = RecordingReranker()
    monkeypatch.setattr(main.default_settings, "WARM_UP_MODELS", True)
    application = create_app()
    application.dependency_overrides.update(app.dependency_overrides)

    async with application.router.lifespan_context(application):
        assert services.embedder.queries == ["warm up"]
        assert services.reranker.calls == 1


async def test_the_lifespan_skips_warm_up_when_disabled(app, services):
    async with app.router.lifespan_context(app):
        assert services.embedder.queries == []


def _settings(**values) -> Settings:
    return Settings(_env_file=None, **values)  # a local .env must not change the result


def test_mcp_hosts_warning_only_in_production_when_empty():
    assert mcp_hosts_warning(_settings(**PROD, MCP_ALLOWED_HOSTS=[])) is not None
    assert mcp_hosts_warning(_settings(**PROD, MCP_ALLOWED_HOSTS=["api.x"])) is None
    assert mcp_hosts_warning(_settings(ENV="development", MCP_ALLOWED_HOSTS=[])) is None
    assert mcp_hosts_warning(_settings(**PROD, MCP_ENABLED=False)) is None


async def test_the_lifespan_logs_the_mcp_hosts_warning(monkeypatch, app, caplog):
    import app.main as main

    monkeypatch.setattr(main, "mcp_hosts_warning", lambda settings: "set MCP_ALLOWED_HOSTS")

    with caplog.at_level(logging.WARNING, logger="app.main"):
        async with app.router.lifespan_context(app):
            pass

    assert [r.getMessage() for r in caplog.records if r.name == "app.main"] == [
        "set MCP_ALLOWED_HOSTS"
    ]


def test_worker_processes_warm_up_the_embedder_on_init(monkeypatch, services):
    from celery.signals import worker_process_init

    import app.tasks.celery_app  # noqa: F401  (connects the handlers)
    from app.core.config import settings

    monkeypatch.setattr(settings, "WARM_UP_MODELS", True)
    worker_process_init.send(sender=None)

    assert services.embedder.queries == ["warm up"]


def test_worker_processes_skip_warm_up_when_disabled(services):
    from celery.signals import worker_process_init

    import app.tasks.celery_app  # noqa: F401  (connects the handlers)

    worker_process_init.send(sender=None)

    assert services.embedder.queries == []
