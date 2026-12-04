"""Shared fixtures.

Tests run against real MongoDB/Redis in throwaway containers. Pinecone, LLMs and
embedding models are always faked, and these env vars stop the real `.env` keys
from ever being used.
"""

import os

_TEST_ENV = {
    "GEMINI_API_KEY": "",
    "PINECONE_API_KEY": "",
    "PINECONE_INDEX_PREFIX": "docintelli-test",
    "CLERK_ISSUER_URL": "https://clerk.test",
    "CLERK_AUTHORIZED_PARTIES": "http://localhost:5173",
    "CLERK_WEBHOOK_SECRET": "",
    "CLERK_SECRET_KEY": "",
    "MONGODB_URI": "mongodb://unused-in-tests:1",
    "REDIS_URL": "redis://unused-in-tests:1/0",
    "CORS_ORIGINS": "",
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "WARM_UP_MODELS": "false",  # never load real models in tests
}
os.environ.update(_TEST_ENV)

import uuid  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
from pymongo import AsyncMongoClient  # noqa: E402
from redis.asyncio import Redis  # noqa: E402
from testcontainers.mongodb import MongoDbContainer  # noqa: E402
from testcontainers.redis import RedisContainer  # noqa: E402

# Import the routes now: they bind `get_services` when first imported, and importing them while the
# `services` fixture has the attribute patched would bind the patch, so a test run in isolation
# would silently talk to an earlier test's fakes.
import app.main  # noqa: E402, F401

# The real dependency the routes declare; the `services` fixture replaces the module attribute.
from app.container import get_services as real_get_services  # noqa: E402


@pytest.fixture(scope="session")
def test_env() -> dict[str, str]:
    return dict(_TEST_ENV)


@pytest.fixture(scope="session")
def mongo_url():
    with MongoDbContainer("mongo:8.2") as container:
        yield container.get_connection_url()


@pytest.fixture
async def db(mongo_url):
    from app.core.database import init_db

    client = AsyncMongoClient(mongo_url)
    name = f"test_{uuid.uuid4().hex}"
    await init_db(client[name])  # the app does this at startup; ASGITransport skips lifespan
    yield client[name]
    await client.drop_database(name)
    await client.close()


@pytest.fixture(scope="session")
def atlas_url():
    """MongoDB with mongot (search) for `-m mongot` tests; see docs/spikes (phase 3)."""
    import time

    from pymongo import MongoClient
    from testcontainers.core.container import DockerContainer

    container = DockerContainer("mongodb/mongodb-atlas-local:8.2").with_exposed_ports(27017)
    container.start()
    try:
        host, port = container.get_container_host_ip(), container.get_exposed_port(27017)
        url = f"mongodb://{host}:{port}/?directConnection=true"
        client = MongoClient(url, serverSelectionTimeoutMS=1000)
        deadline = time.monotonic() + 120
        while True:
            try:
                client.admin.command("ping")
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)
        client.close()
        yield url
    finally:
        container.stop()


@pytest.fixture
def sync_db(mongo_url):
    """The sync driver the Celery worker uses, on its own throwaway database."""
    import pymongo

    client = pymongo.MongoClient(mongo_url)
    name = f"test_{uuid.uuid4().hex}"
    yield client[name]
    client.drop_database(name)
    client.close()


@pytest.fixture(scope="session")
def redis_url():
    with RedisContainer("redis:7-alpine") as container:
        host = container.get_container_host_ip()
        yield f"redis://{host}:{container.get_exposed_port(6379)}/0"


@pytest.fixture
async def redis(redis_url):
    client = Redis.from_url(redis_url)
    await client.flushdb()
    yield client
    await client.aclose()


@pytest.fixture
def services(monkeypatch):
    """Fakes for every port, used by both the API (dependency override) and worker code."""
    from app import container
    from tests.fakes.directory import FakeDirectory
    from tests.fakes.embedder import HashEmbedder
    from tests.fakes.fetcher import DictFetcher
    from tests.fakes.lexical import InMemoryBM25
    from tests.fakes.llm import ScriptedLLM
    from tests.fakes.throttle import RecordingThrottle
    from tests.fakes.vectors import InMemoryVectorIndex

    fakes = container.Services(
        embedder=HashEmbedder(),
        vectors=InMemoryVectorIndex(),
        llm=ScriptedLLM(lambda messages: "scripted answer"),
        fetcher=DictFetcher(),
        lexical=InMemoryBM25,
        throttle=RecordingThrottle(),
        directory=FakeDirectory(),
    )
    monkeypatch.setattr(container, "get_services", lambda: fakes)
    return fakes


@pytest.fixture
def app(db, redis, services):
    from app.core.database import get_db
    from app.core.ratelimit import get_redis
    from app.main import create_app

    application = create_app()
    application.dependency_overrides[get_db] = lambda: db
    application.dependency_overrides[get_redis] = lambda: redis
    application.dependency_overrides[real_get_services] = lambda: services
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
def login(app):
    from app.api.auth import get_principal
    from app.core.workspace import Principal

    def _login(user_id: str, org_id: str | None = None, role: str | None = None) -> None:
        principal = Principal(user_id, org_id, role)
        app.dependency_overrides[get_principal] = lambda: principal

    return _login


@pytest.fixture(autouse=True)
def celery_tasks(monkeypatch):
    """Never enqueue real Celery jobs (that would need a broker); record calls instead.

    `calls` holds `(name, *args)` tuples, e.g. `("ingest", document_id, 1)`.
    """
    from app.tasks import enqueue

    recorder = SimpleNamespace(calls=[], real_enqueue_ingest=enqueue.enqueue_ingest)

    async def ingest(document_id: str, version: int) -> None:
        recorder.calls.append(("ingest", document_id, version))

    async def delete_document(document_id: str) -> None:
        recorder.calls.append(("delete_document", document_id))

    async def delete_project(project_id: str) -> None:
        recorder.calls.append(("delete_project", project_id))

    async def sync_source(source_id: str, run_id: str) -> None:
        recorder.calls.append(("sync_source", source_id, run_id))

    async def delete_source_documents(source_id: str, project_id: str) -> None:
        recorder.calls.append(("delete_source_documents", source_id, project_id))

    monkeypatch.setattr(enqueue, "enqueue_ingest", ingest)
    monkeypatch.setattr(enqueue, "enqueue_sync_source", sync_source)
    monkeypatch.setattr(enqueue, "enqueue_delete_source_documents", delete_source_documents)
    monkeypatch.setattr(enqueue, "enqueue_delete_document", delete_document)
    monkeypatch.setattr(enqueue, "enqueue_delete_project", delete_project)
    return recorder
