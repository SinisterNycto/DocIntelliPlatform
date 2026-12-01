"""Builds the MCP server for one app: tools, the session manager and the auth-wrapped route.

`app.mount` is not used: Starlette redirects `POST /mcp` to `/mcp/`. Instead a plain route sends
`/mcp` to our token gate, which wraps the SDK's ASGI handler (docs/spikes/2026-12-01-phase-7.md).
The server is stateless and answers with plain JSON (no sessions, no SSE streams).
"""

from collections.abc import Callable
from dataclasses import dataclass

from mcp.server.mcpserver import MCPServer
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from pymongo.asynchronous.database import AsyncDatabase
from redis.asyncio import Redis
from starlette.routing import Route

from app.container import Services
from app.core.config import Settings
from app.mcp_server.auth import TokenAuth
from app.mcp_server.tools import register_tools


@dataclass
class McpEndpoint:
    manager: StreamableHTTPSessionManager  # `manager.run()` must be entered in the app lifespan
    routes: list[Route]
    server: MCPServer


def drop_sdk_tracing(server: MCPServer) -> int:
    """Remove the SDK's own tracing middleware (by class name; the list is provisional API). It
    records exception messages on spans and would continue a client's trace; our spans are
    hand-written (app/telemetry). Returns how many were removed."""
    kept = [m for m in server.middleware if type(m).__name__ != "OpenTelemetryMiddleware"]
    removed = len(server.middleware) - len(kept)
    server.middleware[:] = kept
    return removed


def build_mcp(
    settings: Settings,
    get_db: Callable[[], AsyncDatabase],
    get_services: Callable[[], Services],
    get_redis: Callable[[], Redis],
) -> McpEndpoint:
    """A fresh server per app (a session manager can run only once, and tools close over this
    app's dependencies)."""
    server = MCPServer("docintelli")
    drop_sdk_tracing(server)
    register_tools(server, get_db, get_services)
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=settings.mcp_allowed_hosts,
        allowed_origins=[],  # clients are programs, not browsers: any Origin header is refused
    )
    server.streamable_http_app(  # called only to create the session manager; the app is unused
        streamable_http_path="/",
        stateless_http=True,
        json_response=True,
        transport_security=security,
    )
    manager = server.session_manager  # bind now: a later build on this server replaces it
    gate = TokenAuth(StreamableHTTPASGIApp(manager), get_db, get_services, get_redis)
    return McpEndpoint(
        manager, [Route("/mcp", endpoint=gate), Route("/mcp/", endpoint=gate)], server
    )
