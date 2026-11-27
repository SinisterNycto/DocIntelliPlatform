"""Fetches pages from the worker itself, so no third party sees what users ingest.

Redirects are followed by hand so the SSRF guard runs before every request, not only the
first one, and bodies are streamed so a huge response can't exhaust memory.
"""

from collections.abc import Callable
from urllib.parse import urljoin

import httpx

from app.core.net import assert_public_http_url
from app.ports import FetchError, FetchResult, TransientError

MAX_REDIRECTS = 5
USER_AGENT = "DocIntelliBot/2.0"
_REDIRECTS = {301, 302, 303, 307, 308}


class HttpFetcher:
    def __init__(
        self,
        max_bytes: int,
        timeout_s: float,
        transport: httpx.BaseTransport | None = None,
        check_url: Callable[[str], None] = assert_public_http_url,
    ):
        self.max_bytes = max_bytes
        self.check_url = check_url
        self._client = httpx.Client(
            transport=transport,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout_s, connect=min(5.0, timeout_s)),
            headers={"User-Agent": USER_AGENT},
        )

    def fetch(self, url: str, max_bytes: int | None = None) -> FetchResult:
        limit = self.max_bytes if max_bytes is None else max_bytes
        for _ in range(MAX_REDIRECTS + 1):
            self.check_url(url)  # raises UnsafeURLError; DNS may differ per hop
            try:
                with self._client.stream("GET", url) as response:
                    if response.status_code in _REDIRECTS and "location" in response.headers:
                        url = urljoin(url, response.headers["location"])
                        continue
                    self._raise_for_status(response.status_code)
                    content = self._read_capped(response, limit)
                    content_type = response.headers.get("content-type", "")
                    return FetchResult(
                        url=url,
                        content=content,
                        content_type=content_type.split(";", 1)[0].strip().lower(),
                    )
            except httpx.TransportError as exc:
                raise TransientError(f"fetch failed: {exc}") from exc
        raise FetchError("too_many_redirects", f"more than {MAX_REDIRECTS} redirects")

    @staticmethod
    def _raise_for_status(status: int) -> None:
        if status == 429 or status >= 500:
            raise TransientError(f"server answered {status}")
        if status >= 400:
            raise FetchError(f"http_{status}", f"server answered {status}")

    @staticmethod
    def _read_capped(response: httpx.Response, limit: int) -> bytes:
        chunks, size = [], 0
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > limit:
                raise FetchError("too_large", f"response is larger than {limit} bytes")
            chunks.append(chunk)
        return b"".join(chunks)
