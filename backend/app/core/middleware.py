"""Request IDs, security headers and the catch-all error handler."""

import logging
import re
import time
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import telemetry

logger = logging.getLogger(__name__)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
# Response headers the browser client may read; CORSMiddleware and the 500 handler share them.
CORS_EXPOSE_HEADERS = ["Retry-After", "X-Request-ID"]
_VALID_INCOMING_ID = re.compile(r"^[A-Za-z0-9-]{16,64}$")


class RequestContextMiddleware:
    """Assigns every request an ID and adds it plus security headers to the response.

    Pure ASGI (not BaseHTTPMiddleware) so streaming responses pass straight through.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope.get("headers", [])).get(b"x-request-id", b"").decode("latin-1")
        request_id = incoming if _VALID_INCOMING_ID.match(incoming) else uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                for name, value in {**SECURITY_HEADERS, "X-Request-ID": request_id}.items():
                    if name.lower().encode() not in present:
                        headers.append((name.encode(), value.encode()))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})


def route_template(scope: Scope) -> str:
    """The matched route's path template (`/api/threads/{thread_id}/messages`), never the
    concrete path; "unmatched" when no route took the request."""
    route = scope.get("route")
    if route is None:  # plain Starlette routes (the MCP endpoint) don't put themselves in the scope
        app = scope.get("app")
        for candidate in getattr(getattr(app, "router", None), "routes", ()):
            if candidate.matches(scope)[0] is Match.FULL:
                route = candidate
                break
    template = getattr(route, "path", None)
    if not isinstance(template, str) or not template:
        return "unmatched"
    # FastAPI keeps an included router's routes without the prefix (`/api`): the concrete path
    # minus the part this route matched is that prefix, which is fixed text, not a parameter.
    try:
        matched = route.path_format.format_map(scope.get("path_params", {}))
        path = scope.get("path", "")
        if matched and path.endswith(matched):
            return path[: len(path) - len(matched)] + template
    except Exception:
        logger.debug("could not work out the route prefix", exc_info=True)
    return template


class TelemetryMiddleware:
    """One span and one duration measurement per HTTP request, from the route template, the
    method and the status code only: never the path, query, headers or any exception message.

    Pure ASGI, and the outermost middleware, so it sees the whole request including streaming."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not telemetry.enabled():
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "")
        method = method if method in _METHODS else "_OTHER"  # a client can send any token
        status = 500  # what a request that crashes before answering becomes
        started = time.perf_counter()

        async def send_noting_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        with telemetry.span("http.request", **{"http.request.method": method}) as span:
            try:
                await self.app(scope, receive, send_noting_status)
            finally:
                attributes = {
                    "http.route": route_template(scope),
                    "http.request.method": method,
                    "http.response.status_code": status,
                }
                span.set(**attributes)
                if status >= 500:
                    span.fail()
                telemetry.record(
                    "request.duration", (time.perf_counter() - started) * 1000, **attributes
                )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log the real error with its request ID; give the client nothing internal."""
    request_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex
    logger.exception("Unhandled error (request_id=%s)", request_id, exc_info=exc)
    # This runs outside RequestContextMiddleware and CORSMiddleware (in Starlette's
    # ServerErrorMiddleware), so set their headers here too, or the browser can't read the 500.
    headers = {**SECURITY_HEADERS, "X-Request-ID": request_id}
    origin = request.headers.get("origin")
    if origin and origin in getattr(request.app.state, "cors_origins", ()):
        headers["Access-Control-Allow-Origin"] = origin
        headers["Vary"] = "Origin"
        headers["Access-Control-Expose-Headers"] = ", ".join(CORS_EXPOSE_HEADERS)
    return JSONResponse(
        status_code=500,
        content={"detail": "internal server error", "request_id": request_id},
        headers=headers,
    )
