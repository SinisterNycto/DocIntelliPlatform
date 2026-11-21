"""Request IDs, security headers and the catch-all error handler."""

import logging
import re
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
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


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log the real error with its request ID; give the client nothing internal."""
    request_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex
    logger.exception("Unhandled error (request_id=%s)", request_id, exc_info=exc)
    # This runs outside RequestContextMiddleware, so set its headers here too.
    return JSONResponse(
        status_code=500,
        content={"detail": "internal server error", "request_id": request_id},
        headers={**SECURITY_HEADERS, "X-Request-ID": request_id},
    )
