"""HTTP client for the DocIntelli API, with the retry policy the eval needs."""

import json
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import httpx

REQUEST_TIMEOUT_S = 60.0
RATE_LIMIT_BUDGET_S = 600.0
MAX_RETRY_AFTER_S = 65.0
BACKOFF_S = (2, 4, 8)


class ApiError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"api error {status}: {body[:200]}")
        self.status = status
        self.body = body


class ApiClient:
    """429s are waited out (Retry-After, up to a 10-minute budget per call).

    5xx responses and network errors get three retries with 2/4/8 s backoff.
    Any other 4xx raises at once.
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=REQUEST_TIMEOUT_S,
            transport=transport,
        )
        self._sleep = sleep
        self._clock = clock

    def _request(self, method: str, path: str, **kwargs) -> tuple[httpx.Response, float]:
        deadline = self._clock() + RATE_LIMIT_BUDGET_S
        failures = 0
        while True:
            started = self._clock()
            try:
                response = self._http.request(method, path, **kwargs)
            except httpx.TransportError as exc:
                response, error = None, ApiError(0, f"{type(exc).__name__}: {exc}")
            latency = self._clock() - started

            if response is not None:
                if response.status_code == 429 and self._clock() < deadline:
                    retry_after = float(response.headers.get("Retry-After", "5"))
                    self._sleep(min(retry_after, MAX_RETRY_AFTER_S))
                    continue
                if response.status_code < 400:
                    return response, latency
                error = ApiError(response.status_code, response.text)
                if response.status_code < 500:
                    raise error

            if failures >= len(BACKOFF_S):
                raise error
            self._sleep(BACKOFF_S[failures])
            failures += 1

    def create_project(self, name: str) -> str:
        response, _ = self._request("POST", "/api/projects", json={"name": name})
        return response.json()["id"]

    def delete_project(self, project_id: str) -> None:
        self._request("DELETE", f"/api/projects/{project_id}")

    def ingest_url(self, project_id: str, url: str) -> str:
        """Ingest one page as a `url` source that never re-syncs; returns the source's id.

        The source's single document appears once the worker has run the sync, so callers wait
        for it by polling `list_documents`.
        """
        body = {"type": "url", "url": url, "schedule": "off"}
        response, _ = self._request("POST", f"/api/projects/{project_id}/sources", json=body)
        return response.json()["id"]

    def list_sources(self, project_id: str) -> list[dict]:
        response, _ = self._request("GET", f"/api/projects/{project_id}/sources")
        return response.json()

    def upload_pdf(self, project_id: str, path: Path, filename: str) -> str:
        files = {"file": (filename, path.read_bytes(), "application/pdf")}
        response, _ = self._request("POST", f"/api/projects/{project_id}/uploads", files=files)
        return response.json()["document_id"]

    def list_documents(self, project_id: str) -> list[dict]:
        response, _ = self._request("GET", f"/api/projects/{project_id}/documents")
        return response.json()

    def search(self, project_id: str, query: str, top_k: int) -> tuple[list[dict], float]:
        body = {"query": query, "top_k": top_k}
        response, latency = self._request("POST", f"/api/projects/{project_id}/search", json=body)
        return response.json()["results"], latency

    def create_thread(self, project_id: str) -> str:
        response, _ = self._request("POST", f"/api/projects/{project_id}/threads", json={})
        return response.json()["id"]

    def delete_thread(self, thread_id: str) -> None:
        self._request("DELETE", f"/api/threads/{thread_id}")

    def send_message(self, thread_id: str, content: str) -> tuple[dict, float, float | None]:
        """Ask one question in a thread and read the answer stream to its end.

        Returns (reply, latency_s, ttft_s): latency runs from the request to the last event,
        ttft from the request to the first `token` event (None when no token arrived).
        The retry policy applies to the response *before* the stream starts (429, 5xx, network
        errors); a stream that breaks half way raises, because asking again would store a
        second question in the thread.
        """
        path = f"/api/threads/{thread_id}/messages"
        deadline = self._clock() + RATE_LIMIT_BUDGET_S
        failures = 0
        while True:
            started = self._clock()
            try:
                with self._http.stream("POST", path, json={"content": content}) as response:
                    if response.status_code < 400:
                        return self._read_stream(response, started)
                    response.read()
                    if response.status_code == 429 and self._clock() < deadline:
                        retry_after = float(response.headers.get("Retry-After", "5"))
                        self._sleep(min(retry_after, MAX_RETRY_AFTER_S))
                        continue
                    error = ApiError(response.status_code, response.text)
                    if response.status_code < 500:
                        raise error
            except httpx.TransportError as exc:
                error = ApiError(0, f"{type(exc).__name__}: {exc}")

            if failures >= len(BACKOFF_S):
                raise error
            self._sleep(BACKOFF_S[failures])
            failures += 1

    def stream_events(self, thread_id: str, content: str) -> list[tuple[float, str, dict]]:
        """Ask once and keep every event: (milliseconds since the question was sent, name, data).

        No retries: a recording is one request, and any error status raises.
        """
        path = f"/api/threads/{thread_id}/messages"
        started = self._clock()
        try:
            with self._http.stream("POST", path, json={"content": content}) as response:
                if response.status_code >= 400:
                    response.read()
                    raise ApiError(response.status_code, response.text)
                return [
                    (round((self._clock() - started) * 1000, 1), name, data)
                    for name, data in _events(response.iter_lines())
                ]
        except httpx.TransportError as exc:
            raise ApiError(0, f"stream broke: {type(exc).__name__}: {exc}") from exc

    def get_trace(self, message_id: str) -> dict:
        response, _ = self._request("GET", f"/api/messages/{message_id}/trace")
        return response.json()

    def _read_stream(
        self, response: httpx.Response, started: float
    ) -> tuple[dict, float, float | None]:
        tokens: list[str] = []
        retrieval: dict = {}
        citations: dict | None = None
        done: dict = {}
        error: dict | None = None
        ttft: float | None = None
        try:
            for name, data in _events(response.iter_lines()):
                if name == "token":
                    if ttft is None:
                        ttft = self._clock() - started
                    tokens.append(data.get("text", ""))
                elif name == "retrieval":
                    retrieval = data
                elif name == "citations":
                    citations = data
                elif name == "done":
                    done = data
                elif name == "error":
                    error = data
        except httpx.TransportError as exc:
            raise ApiError(0, f"stream broke: {type(exc).__name__}: {exc}") from exc
        latency = self._clock() - started
        if not done and error is None:
            # A stored answer ends with `done`, a failed one with `error`; anything else was
            # cut off, and its partial text must not be scored as an answer.
            error = {
                "code": "stream_incomplete",
                "message": "stream ended without a done or error event",
            }

        reply = {
            "content": citations["content"] if citations else "".join(tokens),
            "citations": citations["citations"] if citations else [],
            "grounded": done.get("grounded"),
            "contexts": [
                {
                    "text": p["text"],
                    "source": {"label": p["label"], "url": p.get("url"), "page": p.get("page")},
                }
                for p in retrieval.get("passages", [])
            ],
            "query": retrieval.get("query"),
            "message_id": done.get("message_id") or retrieval.get("message_id"),
            "error": error,
        }
        return reply, latency, ttft


def _decode(data: list[str]) -> dict:
    try:
        return json.loads("\n".join(data))
    except json.JSONDecodeError as exc:
        raise ApiError(0, f"malformed stream event: {exc}") from exc


def _events(lines: Iterable[str]) -> Iterator[tuple[str, dict]]:
    """Server-sent events as (name, JSON data); `:` comment lines (keepalives) are skipped."""
    name: str | None = None
    data: list[str] = []
    for line in lines:
        if not line:
            if name is not None and data:
                yield name, _decode(data)
            name, data = None, []
        elif line.startswith(":"):
            continue
        else:
            field, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if field == "event":
                name = value
            elif field == "data":
                data.append(value)
    if name is not None and data:  # a final event the server did not terminate
        yield name, _decode(data)
