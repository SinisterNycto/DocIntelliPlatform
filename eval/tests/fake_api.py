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
        return httpx.Response(status, json=payload, headers=headers)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)
