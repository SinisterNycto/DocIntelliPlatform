import asyncio
import logging
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    audit,
    chunks,
    documents,
    health,
    messages,
    projects,
    sources,
    threads,
    tokens,
    webhooks,
    workspace,
)
from app.api.events import EVENT_MODELS
from app.api.openapi import install_openapi, operation_id
from app.api.responses import ErrorResponse
from app.container import get_services, warm_up
from app.core.config import Settings
from app.core.config import settings as default_settings
from app.core.database import get_db, init_db
from app.core.logs import quiet_http_loggers
from app.core.middleware import (
    CORS_EXPOSE_HEADERS,
    RequestContextMiddleware,
    TelemetryMiddleware,
    unhandled_exception_handler,
)
from app.core.migrations import migrate_v1_messages
from app.core.ratelimit import get_redis
from app.mcp_server.server import McpEndpoint, build_mcp
from app.telemetry import configure, shutdown
from app.telemetry.setup import is_configured as telemetry_is_configured

logger = logging.getLogger(__name__)


def _resolver(app: FastAPI, dependency):
    """Calls a FastAPI dependency outside a request, honouring the app's overrides (tests)."""
    return lambda: app.dependency_overrides.get(dependency, dependency)()


async def _close_directory(app: FastAPI) -> None:
    """Close the membership client at shutdown, without building services only to close them."""
    override = app.dependency_overrides.get(get_services)
    if override is None and not get_services.cache_info().currsize:
        return
    directory = (override or get_services)().directory
    aclose = getattr(directory, "aclose", None)
    if aclose is not None:
        await aclose()


def mcp_hosts_warning(settings: Settings) -> str | None:
    """Text to log when production MCP would refuse every request (no allowed Host headers)."""
    if settings.ENV == "production" and settings.MCP_ENABLED and not settings.MCP_ALLOWED_HOSTS:
        return (
            "MCP_ALLOWED_HOSTS is empty, so the MCP server at /mcp refuses every request in "
            "production: set it to the API's public host name"
        )
    return None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or default_settings
    quiet_http_loggers()
    public_docs = settings.ENV != "production"
    mcp: list[McpEndpoint] = []  # filled below, once the app exists (it needs the app's overrides)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with AsyncExitStack() as stack:
            # Callbacks run in reverse order: the MCP managers stop first, then the membership
            # client closes (also when startup failed), and telemetry flushes last.
            if not telemetry_is_configured():
                configure("docintelli-api")
                stack.push_async_callback(asyncio.to_thread, shutdown)
            stack.push_async_callback(_close_directory, app)
            db = _resolver(app, get_db)()
            await init_db(db)
            await migrate_v1_messages(db)
            if warning := mcp_hosts_warning(settings):
                logger.warning(warning)
            # Before the server accepts connections, so a healthy API has its models loaded.
            if settings.WARM_UP_MODELS:
                await asyncio.to_thread(warm_up, _resolver(app, get_services)())
            for endpoint in mcp:
                await stack.enter_async_context(endpoint.manager.run())
            yield

    app = FastAPI(
        title="Documentation Intelligence Platform API",
        description="API for ingesting docs, managing projects, and RAG chat.",
        version="1.0.0",
        lifespan=lifespan,
        generate_unique_id_function=operation_id,
        docs_url="/docs" if public_docs else None,
        redoc_url="/redoc" if public_docs else None,
        openapi_url="/openapi.json" if public_docs else None,
    )

    app.state.cors_origins = settings.cors_origins  # the 500 handler answers CORS itself
    # Auth is a bearer token, not a cookie, so credentials stay off.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=CORS_EXPOSE_HEADERS,  # for the browser client to read
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(TelemetryMiddleware)  # last added = outermost: it times everything
    app.add_exception_handler(Exception, unhandled_exception_handler)

    app.include_router(health.router, prefix="/api/health", tags=["health"])
    app.include_router(audit.router, prefix="/api/audit", tags=["audit"])
    app.include_router(workspace.router, prefix="/api/workspace", tags=["workspace"])
    app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
    app.include_router(threads.router, prefix="/api", tags=["threads"])
    app.include_router(messages.router, prefix="/api", tags=["messages"])
    app.include_router(chunks.router, prefix="/api/chunks", tags=["chunks"])
    app.include_router(documents.router, prefix="/api", tags=["documents"])
    app.include_router(sources.router, prefix="/api", tags=["sources"])
    app.include_router(tokens.router, prefix="/api/tokens", tags=["tokens"])
    app.include_router(webhooks.router, prefix="/api/webhooks", tags=["webhooks"])

    @app.get("/", include_in_schema=False)
    def read_root():
        return {"message": "Welcome to the Documentation Intelligence Platform API"}

    if settings.MCP_ENABLED:
        endpoint = build_mcp(
            settings,
            _resolver(app, get_db),
            _resolver(app, get_services),
            _resolver(app, get_redis),
        )
        mcp.append(endpoint)
        app.router.routes.extend(endpoint.routes)  # plain routes: not in the OpenAPI schema

    install_openapi(app, extra_models=(*EVENT_MODELS, ErrorResponse))
    return app


app = create_app()
