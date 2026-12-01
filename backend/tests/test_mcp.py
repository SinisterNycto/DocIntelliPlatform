"""The MCP server: token auth in front of three read-only tools, over real HTTP (in process)."""

import contextlib
import json
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from bson import ObjectId
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import MCPServer

from app.core.config import Settings
from app.core.config import settings as default_settings
from app.core.database import get_db
from app.core.ratelimit import get_redis
from app.core.workspace import Principal
from app.main import create_app
from app.mcp_server.server import build_mcp, drop_sdk_tracing
from app.services.tokens import create_token
from tests.conftest import real_get_services
from tests.fakes.directory import FakeDirectory
from tests.fakes.embedder import HashEmbedder  # noqa: F401  (documents the embedder in use)
from tests.seed import add_chunks, seed_document

INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
POST_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def build_app(db, redis, services, **overrides):
    settings = default_settings.model_copy(
        update={"MCP_ALLOWED_HOSTS": ["testserver"], **overrides}
    )
    app = create_app(settings)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_redis] = lambda: redis
    app.dependency_overrides[real_get_services] = lambda: services
    return app


@pytest.fixture
def mcp_app(db, redis, services):
    return build_app(db, redis, services)


@contextlib.asynccontextmanager
async def running(app, token=None, headers=None):
    """The app with its lifespan running (ASGITransport doesn't), and an HTTP client for it."""
    all_headers = dict(headers or {})
    if token is not None:
        all_headers["Authorization"] = f"Bearer {token}"
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(
            transport=transport, base_url="http://testserver", headers=all_headers
        ) as http:
            yield http


async def raw(http, headers=None):
    return await http.post("/mcp", json=INIT, headers={**POST_HEADERS, **(headers or {})})


async def call(http, name, **arguments):
    """One tool call through the real MCP client; returns the `CallToolResult`."""
    async with Client(streamable_http_client("http://testserver/mcp", http_client=http)) as client:
        return await client.call_tool(name, arguments)


def data(result):
    assert not result.is_error, result.content
    structured = result.structured_content
    if structured is not None and set(structured) == {"result"}:
        return structured["result"]
    return structured if structured is not None else json.loads(result.content[0].text)


def error_text(result) -> str:
    """The message a tool raised; the SDK puts "Error executing tool <name>: " in front."""
    assert result.is_error
    return result.content[0].text.partition(": ")[2]


async def token_for(db, user_id, org_id=None):
    plain, _ = await create_token(
        db, Principal(user_id, org_id, "admin" if org_id else None), "t", 30
    )
    return plain


async def add_project(db, user_id, name="p", org_id=None, **extra) -> str:
    oid = ObjectId()
    await db.projects.insert_one(
        {
            "_id": oid,
            "user_id": user_id,
            "org_id": org_id,
            "name": name,
            "description": "d",
            **extra,
        }
    )
    return str(oid)


# --- authentication ---------------------------------------------------------------------------


async def test_rejected_credentials_all_get_the_same_401(mcp_app, db):
    live = await token_for(db, "user_a")
    expired = await token_for(db, "user_a")
    revoked = await token_for(db, "user_a")
    await db.api_tokens.update_one(
        {"prefix": expired[4:12]}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(days=1)}}
    )
    await db.api_tokens.update_one(
        {"prefix": revoked[4:12]}, {"$set": {"revoked_at": datetime.now(UTC)}}
    )
    unknown = "dik_" + "A" * 8 + "_" + "B" * 43
    async with running(mcp_app) as http:
        ok = await raw(http, {"Authorization": f"Bearer {live}"})
        assert ok.status_code == 200
        bodies = set()
        for header in (
            None,
            "Basic abc",
            "Bearer",
            "Bearer ",
            "Bearer not-a-token",
            f"Bearer {unknown}",
            f"Bearer {expired}",
            f"Bearer {revoked}",
            f"Bearer {live[:-1]}x",
        ):
            response = await raw(http, {"Authorization": header} if header else None)
            assert response.status_code == 401, header
            assert response.headers["WWW-Authenticate"] == "Bearer"
            bodies.add(response.text)
        assert len(bodies) == 1


async def test_clerk_and_eval_bearer_tokens_are_not_accepted(mcp_app, monkeypatch):
    eval_token = "e" * 40
    monkeypatch.setattr(default_settings, "EVAL_AUTH_TOKEN", eval_token)
    clerk_style = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ1c2VyXzEifQ.c2ln"
    async with running(mcp_app) as http:
        for token in (eval_token, clerk_style):
            response = await raw(http, {"Authorization": f"Bearer {token}"})
            assert response.status_code == 401


async def test_no_tool_runs_without_a_valid_token(mcp_app, db):
    await add_project(db, "user_a")
    async with running(mcp_app) as http:
        response = await http.post(
            "/mcp",
            headers=POST_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "list_projects", "arguments": {}},
            },
        )
    assert response.status_code == 401
    assert "p" not in response.text


async def test_org_token_of_a_removed_member_is_401(mcp_app, db, services):
    token = await token_for(db, "user_a", "org_1")
    services.directory = FakeDirectory({("user_a", "org_1")})
    async with running(mcp_app, token) as http:
        assert (await raw(http)).status_code == 200
        services.directory.memberships.clear()
        response = await raw(http)
    assert response.status_code == 401


async def test_directory_down_is_503_and_returns_no_data(mcp_app, db, services):
    token = await token_for(db, "user_a", "org_1")
    await add_project(db, "user_a", org_id="org_1")
    services.directory = FakeDirectory({("user_a", "org_1")}, down=True)
    async with running(mcp_app, token) as http:
        response = await raw(http)
    assert response.status_code == 503
    assert "result" not in response.text and "tools" not in response.text


async def test_no_directory_at_all_is_503_for_an_org_token(mcp_app, db, services):
    token = await token_for(db, "user_a", "org_1")
    services.directory = None
    async with running(mcp_app, token) as http:
        assert (await raw(http)).status_code == 503


async def test_personal_token_never_asks_the_directory(mcp_app, db, services):
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        assert (await raw(http)).status_code == 200
    assert services.directory.calls == []


async def test_the_61st_call_in_a_minute_is_429(mcp_app, db):
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        statuses = [(await raw(http)).status_code for _ in range(60)]
        blocked = await raw(http)
    assert statuses == [200] * 60
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 60


async def test_the_limit_is_per_user(mcp_app, db):
    a, b = await token_for(db, "user_a"), await token_for(db, "user_b")
    async with running(mcp_app) as http:
        for _ in range(61):
            await raw(http, {"Authorization": f"Bearer {a}"})
        assert (await raw(http, {"Authorization": f"Bearer {a}"})).status_code == 429
        assert (await raw(http, {"Authorization": f"Bearer {b}"})).status_code == 200


async def test_foreign_host_is_421_and_any_origin_is_403(mcp_app, db):
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        assert (await raw(http, {"Host": "evil.example.com"})).status_code == 421
        assert (await raw(http, {"Origin": "http://testserver"})).status_code == 403
        assert (await raw(http, {"Origin": "https://evil.example.com"})).status_code == 403
        assert (await raw(http)).status_code == 200


async def test_last_used_at_is_set_and_not_rewritten_within_a_minute(mcp_app, db):
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        await raw(http)
        first = (await db.api_tokens.find_one({"prefix": token[4:12]}))["last_used_at"]
        assert first is not None
        await raw(http)
        second = (await db.api_tokens.find_one({"prefix": token[4:12]}))["last_used_at"]
        assert second == first
        await db.api_tokens.update_one(
            {"prefix": token[4:12]}, {"$set": {"last_used_at": first - timedelta(minutes=5)}}
        )
        await raw(http)
        third = (await db.api_tokens.find_one({"prefix": token[4:12]}))["last_used_at"]
        assert third > first - timedelta(minutes=1)


async def test_mcp_disabled_means_no_route(db, redis, services):
    app = build_app(db, redis, services, MCP_ENABLED=False)
    token = await token_for(db, "user_a")
    async with running(app, token) as http:
        response = await raw(http)
    assert response.status_code == 404


async def test_mcp_is_not_part_of_the_rest_contract(mcp_app):
    schema = mcp_app.openapi()
    assert not [path for path in schema["paths"] if path.startswith("/mcp")]


async def test_a_server_error_carries_no_exception_text(mcp_app, db, monkeypatch):
    token = await token_for(db, "user_a")
    pid = await add_project(db, "user_a")

    async def boom(*args, **kwargs):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr("app.mcp_server.tools.retrieve", boom)
    async with running(mcp_app, token) as http:
        result = await call(http, "search_project", project_id=pid, query="x")
    assert result.is_error
    assert result.content[0].text == "Error executing tool search_project"


# --- list_projects ----------------------------------------------------------------------------


async def test_personal_token_lists_only_personal_projects(mcp_app, db):
    mine = await add_project(db, "user_a", "mine")
    await add_project(db, "user_a", "team", org_id="org_1")
    await add_project(db, "user_b", "theirs")
    await add_project(db, "user_a", "going", status="deleting")
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        projects = data(await call(http, "list_projects"))
    assert [(p["project_id"], p["name"]) for p in projects] == [(mine, "mine")]


async def test_org_token_lists_only_that_orgs_projects(mcp_app, db, services):
    await add_project(db, "user_a", "mine")
    team = await add_project(db, "user_b", "team", org_id="org_1")
    await add_project(db, "user_b", "other team", org_id="org_2")
    services.directory = FakeDirectory({("user_a", "org_1")})
    token = await token_for(db, "user_a", "org_1")
    async with running(mcp_app, token) as http:
        projects = data(await call(http, "list_projects"))
    assert [p["project_id"] for p in projects] == [team]


async def test_tools_are_read_only_and_say_text_is_untrusted(mcp_app, db):
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        async with Client(
            streamable_http_client("http://testserver/mcp", http_client=http)
        ) as client:
            tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == {"list_projects", "search_project", "get_document"}
    for tool in tools:
        assert tool.annotations is not None and tool.annotations.read_only_hint is True
    for name in ("search_project", "get_document"):
        description = next(t.description for t in tools if t.name == name)
        assert "untrusted" in description.lower()


# --- search_project ---------------------------------------------------------------------------


async def test_search_returns_text_and_where_it_came_from(mcp_app, db, services):
    pid = await add_project(db, "user_a")
    doc = await seed_document(
        db,
        services,
        pid,
        [("Retries are configured on the transport.", 3)],
        kind="upload",
        uri="a.pdf",
        filename="a.pdf",
    )
    await db.chunks.update_one({"document_id": doc}, {"$set": {"heading_path": ["Net", "Retry"]}})
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        hits = data(await call(http, "search_project", project_id=pid, query="retries transport"))
    assert len(hits) == 1
    hit = hits[0]
    assert hit["text"] == "Retries are configured on the transport."
    assert hit["heading_path"] == ["Net", "Retry"]
    assert hit["document_id"] == doc
    assert hit["label"] == "a.pdf (page 3)"
    assert hit["url"] is None
    assert hit["page"] == 3


async def test_search_url_document_has_a_url(mcp_app, db, services):
    pid = await add_project(db, "user_a")
    await seed_document(db, services, pid, ["Retries happen."], uri="https://x.dev/a")
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        hits = data(await call(http, "search_project", project_id=pid, query="retries"))
    assert hits[0]["url"] == "https://x.dev/a"


@pytest.mark.parametrize("top_k", [0, 11])
async def test_search_rejects_top_k_out_of_range(mcp_app, db, top_k):
    pid = await add_project(db, "user_a")
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        result = await call(http, "search_project", project_id=pid, query="x", top_k=top_k)
    assert result.is_error


async def test_search_top_k_limits_results(mcp_app, db, services):
    pid = await add_project(db, "user_a")
    await seed_document(db, services, pid, [f"retry text number {n}" for n in range(6)])
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        three = data(await call(http, "search_project", project_id=pid, query="retry", top_k=3))
        default = data(await call(http, "search_project", project_id=pid, query="retry"))
    assert len(three) == 3
    assert len(default) == 5


async def test_missing_malformed_and_foreign_projects_get_the_same_error(mcp_app, db, services):
    foreign = await add_project(db, "user_b")
    team = await add_project(db, "user_a", org_id="org_1")  # not the token's workspace
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        messages = set()
        for project_id in (foreign, team, str(ObjectId()), "not-an-id"):
            for tool, extra in (
                ("search_project", {"query": "x"}),
                ("get_document", {"document_id": str(ObjectId())}),
            ):
                messages.add(error_text(await call(http, tool, project_id=project_id, **extra)))
    assert messages == {"project not found"}


async def test_a_document_being_deleted_is_not_searchable_or_readable(mcp_app, db, services):
    pid = await add_project(db, "user_a")
    doc = await seed_document(db, services, pid, ["Retries are configured."])
    await db.documents.update_one({"_id": ObjectId(doc)}, {"$set": {"status": "deleting"}})
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        hits = data(await call(http, "search_project", project_id=pid, query="retries"))
        read = await call(http, "get_document", project_id=pid, document_id=doc)
    assert hits == []
    assert error_text(read) == "document not found"


async def test_another_embedder_says_to_create_a_new_project(mcp_app, db):
    pid = await add_project(db, "user_a", embedder_id="some/other-model")
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        result = await call(http, "search_project", project_id=pid, query="x")
    text = error_text(result)
    assert "create a new project" in text
    assert "some/other-model" in text


# --- get_document -----------------------------------------------------------------------------


async def test_get_document_missing_malformed_and_foreign_ids_get_the_same_error(
    mcp_app, db, services
):
    pid = await add_project(db, "user_a")
    other = await add_project(db, "user_a", "other")
    in_other = await seed_document(db, services, other, ["text"])
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        messages = {
            error_text(await call(http, "get_document", project_id=pid, document_id=doc_id))
            for doc_id in (in_other, str(ObjectId()), "nope")
        }
    assert messages == {"document not found"}


async def test_get_document_returns_the_whole_text_in_chunk_order(mcp_app, db, services):
    pid = await add_project(db, "user_a")
    doc = await seed_document(db, services, pid, ["first part", "second part", "third part"])
    await db.documents.update_one({"_id": ObjectId(doc)}, {"$set": {"title": "Guide"}})
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        result = data(await call(http, "get_document", project_id=pid, document_id=doc))
    assert result == {
        "title": "Guide",
        "version": 1,
        "text": "first part\n\nsecond part\n\nthird part",
        "next_cursor": None,
    }


async def test_get_document_pages_walk_to_the_end(mcp_app, db, services):
    pid = await add_project(db, "user_a")
    texts = ["a" * 9000, "b" * 9000, "c" * 9000, "d" * 100]
    doc = await seed_document(db, services, pid, texts)
    token = await token_for(db, "user_a")
    pages, cursor = [], 0
    async with running(mcp_app, token) as http:
        while cursor is not None:
            page = data(
                await call(http, "get_document", project_id=pid, document_id=doc, cursor=cursor)
            )
            pages.append(page["text"])
            cursor = page["next_cursor"]
        past_end = data(
            await call(http, "get_document", project_id=pid, document_id=doc, cursor=99)
        )
    assert all(len(p) <= 20_000 for p in pages)
    assert len(pages) == 2
    assert "\n\n".join(pages) == "\n\n".join(texts)
    assert past_end["text"] == "" and past_end["next_cursor"] is None


async def test_one_oversized_chunk_is_returned_whole(mcp_app, db, services):
    pid = await add_project(db, "user_a")
    doc = await seed_document(db, services, pid, ["x" * 30_000, "tail"])
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        first = data(await call(http, "get_document", project_id=pid, document_id=doc))
        second = data(
            await call(
                http,
                "get_document",
                project_id=pid,
                document_id=doc,
                cursor=first["next_cursor"],
            )
        )
    assert first["text"] == "x" * 30_000 and first["next_cursor"] == 1
    assert second == {"title": doc_title(doc), "version": 1, "text": "tail", "next_cursor": None}


def doc_title(doc_id):  # the seeded document has no title: the label stands in
    return "https://x.dev/a"


async def test_get_document_reads_the_active_version_and_it_changes_on_reingest(
    mcp_app, db, services
):
    pid = await add_project(db, "user_a")
    doc = await seed_document(db, services, pid, ["old text"])
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        before = data(await call(http, "get_document", project_id=pid, document_id=doc))
        await add_chunks(db, services, pid, doc, 2, ["new text"])
        await db.documents.update_one(
            {"_id": ObjectId(doc)}, {"$set": {"version": 2, "active_version": 2}}
        )
        after = data(await call(http, "get_document", project_id=pid, document_id=doc))
    assert (before["version"], before["text"]) == (1, "old text")
    assert (after["version"], after["text"]) == (2, "new text")


async def test_get_document_negative_cursor_is_rejected(mcp_app, db, services):
    pid = await add_project(db, "user_a")
    doc = await seed_document(db, services, pid, ["text"])
    token = await token_for(db, "user_a")
    async with running(mcp_app, token) as http:
        result = await call(http, "get_document", project_id=pid, document_id=doc, cursor=-1)
    assert result.is_error


def test_settings_defaults():
    settings = Settings()
    assert settings.MCP_ENABLED is True
    assert Settings(MCP_ALLOWED_HOSTS="a.example, b.example:*").MCP_ALLOWED_HOSTS == [
        "a.example",
        "b.example:*",
    ]
    dev = Settings(ENV="development", MCP_ALLOWED_HOSTS="").mcp_allowed_hosts
    assert dev == ["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"]
    assert Settings(MCP_ALLOWED_HOSTS="x.example").mcp_allowed_hosts == ["x.example"]


async def test_shutdown_closes_the_directory_client(mcp_app, services):
    closed = []

    class Directory(FakeDirectory):
        async def aclose(self):
            closed.append(True)

    services.directory = Directory()
    async with running(mcp_app):
        assert closed == []
    assert closed == [True]


async def test_directory_closes_even_when_startup_or_the_body_fails(mcp_app, services, monkeypatch):
    closed = []

    class Directory(FakeDirectory):
        async def aclose(self):
            closed.append(True)

    services.directory = Directory()

    async def broken(db):
        raise RuntimeError("no database")

    monkeypatch.setattr("app.main.init_db", broken)
    with pytest.raises(RuntimeError, match="no database"):
        async with running(mcp_app):
            pytest.fail("the app must not start")
    assert closed == [True]

    monkeypatch.undo()
    with pytest.raises(ExceptionGroup):  # the MCP session manager's task group wraps it
        async with running(mcp_app):
            raise RuntimeError("crashed while running")
    assert closed == [True, True]


def test_the_sdk_tracing_middleware_is_not_in_our_server():
    def names(server):
        return [type(m).__name__ for m in server.middleware]

    assert "OpenTelemetryMiddleware" in names(MCPServer("probe"))  # the SDK default being removed
    probe = MCPServer("probe")
    assert drop_sdk_tracing(probe) == 1
    assert "OpenTelemetryMiddleware" not in names(probe)

    endpoint = build_mcp(default_settings, lambda: None, lambda: None, lambda: None)
    assert "OpenTelemetryMiddleware" not in names(endpoint.server)
    assert names(endpoint.server) == names(probe)  # the rest of the SDK's middleware is kept
