"""Fetches pages from the worker itself, so no third party sees what users ingest.

Redirects are followed by hand so the SSRF guard runs before every request, not only the
first one, and bodies are streamed so a huge response can't exhaust memory. Each request goes
to an address the guard returned (the URL's host is swapped for it, with the original name kept
in the Host header and the TLS server name), so a DNS answer that changes after the check cannot
send it somewhere else.
"""

import ipaddress
from collections.abc import Callable
from urllib.parse import urljoin

import httpx

from app.core.net import resolve_public_addresses
from app.ports import FetchError, FetchResult, TransientError

MAX_REDIRECTS = 5
USER_AGENT = "DocIntelliBot/2.0"
_REDIRECTS = {301, 302, 303, 307, 308}


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


class HttpFetcher:
    def __init__(
        self,
        max_bytes: int,
        timeout_s: float,
        transport: httpx.BaseTransport | None = None,
        resolve: Callable[[str], list[str]] = resolve_public_addresses,
    ):
        self.max_bytes = max_bytes
        self.resolve = resolve
        self._client = httpx.Client(
            transport=transport,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout_s, connect=min(5.0, timeout_s)),
            trust_env=False,  # no proxy or CA settings from the environment
            limits=httpx.Limits(max_keepalive_connections=0),  # never reuse a connection
            headers={"User-Agent": USER_AGENT},
        )

    def fetch(self, url: str, max_bytes: int | None = None) -> FetchResult:
        limit = self.max_bytes if max_bytes is None else max_bytes
        for _ in range(MAX_REDIRECTS + 1):
            addresses = self.resolve(url)  # raises UnsafeURLError; once per hop
            response = self._connect(url, addresses)
            try:
                if response.status_code in _REDIRECTS and "location" in response.headers:
                    url = urljoin(url, response.headers["location"])  # the name, not the address
                    continue
                self._raise_for_status(response.status_code)
                try:
                    content = self._read_capped(response, limit)
                except httpx.TransportError as exc:
                    raise TransientError(f"fetch failed: {exc}") from exc
                content_type = response.headers.get("content-type", "")
                return FetchResult(
                    url=url,
                    content=content,
                    content_type=content_type.split(";", 1)[0].strip().lower(),
                )
            finally:
                response.close()
        raise FetchError("too_many_redirects", f"more than {MAX_REDIRECTS} redirects")

    def _connect(self, url: str, addresses: list[str]) -> httpx.Response:
        """Send the request to each address in turn until one accepts the connection."""
        target = httpx.URL(url)
        host = target.raw_host.decode("ascii")  # IDNA-encoded and lowercased
        host_header = f"[{host}]" if ":" in host else host
        if target.port is not None:
            host_header += f":{target.port}"
        extensions = {} if _is_ip(host) else {"sni_hostname": host}

        last: httpx.TransportError | None = None
        for address in addresses:
            request = self._client.build_request(
                "GET",
                target.copy_with(host=address),
                headers={"Host": host_header},
                extensions=extensions,
            )
            try:
                return self._client.send(request, stream=True)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last = exc
            except httpx.TransportError as exc:
                raise TransientError(f"fetch failed: {exc}") from exc
        raise TransientError(f"fetch failed: {last}") from last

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
