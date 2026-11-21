"""HTTP client for the DocIntelli API, with the retry policy the eval needs."""

import time
from collections.abc import Callable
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
        response, _ = self._request("POST", "/api/projects/", json={"name": name})
        return response.json()["_id"]

    def delete_project(self, project_id: str) -> None:
        self._request("DELETE", f"/api/projects/{project_id}")

    def ingest_url(self, project_id: str, url: str) -> str:
        body = {"project_id": project_id, "url": url}
        response, _ = self._request("POST", "/api/documents/url", json=body)
        return response.json()["document_id"]

    def upload_pdf(self, project_id: str, path: Path, filename: str) -> str:
        files = {"file": (filename, path.read_bytes(), "application/pdf")}
        response, _ = self._request(
            "POST", "/api/documents/upload", params={"project_id": project_id}, files=files
        )
        return response.json()["document_id"]

    def list_documents(self, project_id: str) -> list[dict]:
        response, _ = self._request("GET", f"/api/documents/project/{project_id}")
        return response.json()

    def search(self, project_id: str, query: str, top_k: int) -> tuple[list[dict], float]:
        body = {"query": query, "top_k": top_k}
        response, latency = self._request("POST", f"/api/projects/{project_id}/search", json=body)
        return response.json()["results"], latency

    def chat(self, project_id: str, content: str) -> tuple[dict, float]:
        body = {"project_id": project_id, "content": content}
        response, latency = self._request("POST", "/api/chat/", json=body)
        return response.json(), latency

    def clear_chat(self, project_id: str) -> None:
        self._request("DELETE", f"/api/chat/project/{project_id}")
