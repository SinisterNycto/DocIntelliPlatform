"""A scripted stand-in for the DocIntelli API, served through httpx.MockTransport."""

import json
import re
from collections import defaultdict, deque
from collections.abc import Callable

import httpx

Reply = tuple[int, object] | tuple[int, object, dict[str, str]]


class FakeApi:
    """Route handlers keyed by (method, path regex).

    `queue(...)` replies are served once, in order, before the route's default.
    Every request is appended to `log` as (method, path, parsed JSON body or None).
    """

    def __init__(self):
        self.defaults: dict[tuple[str, str], Callable[[httpx.Request], Reply]] = {}
        self.queues: dict[tuple[str, str], deque[Reply]] = defaultdict(deque)
        self.log: list[tuple[str, str, object]] = []

    def route(self, method: str, pattern: str, reply: Reply | Callable[[httpx.Request], Reply]):
        self.defaults[(method, pattern)] = reply if callable(reply) else (lambda _r: reply)
        return self

    def queue(self, method: str, pattern: str, *replies: Reply):
        self.queues[(method, pattern)].extend(replies)
        return self

    def calls(self, method: str, pattern: str) -> list[object]:
        return [b for m, p, b in self.log if m == method and re.fullmatch(pattern, p)]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = None
        if request.headers.get("content-type", "").startswith("application/json"):
            body = json.loads(request.content or b"null")
        self.log.append((request.method, path, body))
        for (method, pattern), queued in self.queues.items():
            if method == request.method and re.fullmatch(pattern, path) and queued:
                return self._response(queued.popleft())
        for (method, pattern), handler in self.defaults.items():
            if method == request.method and re.fullmatch(pattern, path):
                return self._response(handler(request))
        return httpx.Response(404, json={"detail": "no fake route"})

    @staticmethod
    def _response(reply: Reply) -> httpx.Response:
        status, payload, *rest = reply
        headers = rest[0] if rest else {}
        if payload is None:
            return httpx.Response(status, headers=headers)
        if isinstance(payload, bytes):  # a server-sent events body
            return httpx.Response(
                status, content=payload, headers={"content-type": "text/event-stream", **headers}
            )
        return httpx.Response(status, json=payload, headers=headers)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def sse_body(*events: tuple[str, object]) -> bytes:
    """A `text/event-stream` body, framed like the API's (CRLF line ends, a keepalive comment)."""
    parts = [": keepalive\r\n\r\n"]
    for name, data in events:
        parts.append(f"event: {name}\r\ndata: {json.dumps(data)}\r\n\r\n")
    return "".join(parts).encode()


def sse_reply(*events: tuple[str, object]) -> Reply:
    return 200, sse_body(*events)


PASSAGE = {
    "n": 1,
    "chunk_id": "c1",
    "document_id": "d1",
    "label": "a.pdf (page 1)",
    "url": None,
    "page": 1,
    "heading_path": [],
    "text": "chunk",
}
CITATION = {k: PASSAGE[k] for k in ("n", "chunk_id", "document_id", "label", "url", "page")}


def answer_events(
    text: str = "Five seconds [1].", *, passages=(PASSAGE,), citations=(CITATION,), grounded=True
) -> list[tuple[str, object]]:
    """The five event kinds of a stored answer, in the order the API sends them."""
    midpoint = len(text) // 2
    return [
        (
            "retrieval",
            {
                "thread_id": "t1",
                "user_message_id": "m1",
                "message_id": "m2",
                "query": "standalone question",
                "passages": list(passages),
            },
        ),
        ("token", {"text": text[:midpoint]}),
        ("token", {"text": text[midpoint:]}),
        ("citations", {"content": text, "citations": list(citations)}),
        ("done", {"message_id": "m2", "grounded": grounded, "refused": False}),
    ]
