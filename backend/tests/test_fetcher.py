from urllib.parse import urlsplit

import httpx
import pytest

from app.adapters.fetcher import HttpFetcher
from app.core.net import UnsafeURLError
from app.ports import FetchError, TransientError

PRIVATE_HOSTS = {"169.254.169.254", "localhost", "internal.corp"}


class Checker:
    """Stands in for the DNS-based SSRF guard: refuses a fixed set of hosts, records calls."""

    def __init__(self):
        self.checked: list[str] = []

    def __call__(self, url: str) -> None:
        self.checked.append(url)
        if urlsplit(url).hostname in PRIVATE_HOSTS:
            raise UnsafeURLError("host resolves to a non-public address")


def _fetcher(handler, max_bytes: int = 1000, checker: Checker | None = None) -> HttpFetcher:
    return HttpFetcher(
        max_bytes=max_bytes,
        timeout_s=5,
        transport=httpx.MockTransport(handler),
        check_url=checker or Checker(),
    )


def test_fetch_returns_content_and_type():
    def handler(request):
        assert request.headers["user-agent"] == "DocIntelliBot/2.0"
        return httpx.Response(
            200, content=b"<h1>Hi</h1>", headers={"content-type": "Text/HTML; charset=utf-8"}
        )

    result = _fetcher(handler).fetch("https://docs.example.com/page")

    assert result.content == b"<h1>Hi</h1>"
    assert result.content_type == "text/html"
    assert result.url == "https://docs.example.com/page"


def test_redirect_to_private_address_refused():
    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})

    with pytest.raises(UnsafeURLError):
        _fetcher(handler).fetch("https://docs.example.com/start")

    assert requests == ["https://docs.example.com/start"]


def test_redirect_followed_and_rechecked():
    checker = Checker()
    hops = {
        "https://a.example.com/1": httpx.Response(
            301, headers={"location": "https://b.example.com/2"}
        ),
        "https://b.example.com/2": httpx.Response(302, headers={"location": "/3"}),
        "https://b.example.com/3": httpx.Response(
            200, content=b"final", headers={"content-type": "text/plain"}
        ),
    }

    result = _fetcher(lambda request: hops[str(request.url)], checker=checker).fetch(
        "https://a.example.com/1"
    )

    assert result.content == b"final"
    assert result.url == "https://b.example.com/3"
    assert checker.checked == list(hops)


def test_redirect_limit():
    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(
            302, headers={"location": f"https://loop.example.com/{len(requests)}"}
        )

    with pytest.raises(FetchError) as excinfo:
        _fetcher(handler).fetch("https://loop.example.com/0")

    assert excinfo.value.code == "too_many_redirects"
    assert len(requests) == 6


def test_too_large_stops_reading():
    def handler(request):
        return httpx.Response(200, content=b"x" * 1001, headers={"content-type": "text/plain"})

    with pytest.raises(FetchError) as excinfo:
        _fetcher(handler, max_bytes=1000).fetch("https://docs.example.com/big")

    assert excinfo.value.code == "too_large"


def test_exactly_max_bytes_is_fine():
    def handler(request):
        return httpx.Response(200, content=b"x" * 1000, headers={"content-type": "text/plain"})

    assert (
        len(_fetcher(handler, max_bytes=1000).fetch("https://docs.example.com/ok").content) == 1000
    )


@pytest.mark.parametrize("status", [429, 503])
def test_overload_is_transient(status):
    with pytest.raises(TransientError):
        _fetcher(lambda request: httpx.Response(status)).fetch("https://docs.example.com/x")


def test_connection_error_is_transient():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(TransientError):
        _fetcher(handler).fetch("https://docs.example.com/x")


def test_404_is_fetch_error():
    with pytest.raises(FetchError) as excinfo:
        _fetcher(lambda request: httpx.Response(404)).fetch("https://docs.example.com/missing")

    assert excinfo.value.code == "http_404"


def test_initial_url_checked_before_any_request():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200)

    with pytest.raises(UnsafeURLError):
        _fetcher(handler).fetch("http://internal.corp/wiki")

    assert requests == []


def test_container_builds_fetcher_from_settings(monkeypatch):
    from app import container
    from app.core.config import settings

    monkeypatch.setattr(settings, "FETCH_MAX_MB", 3)

    fetcher = container._build_fetcher()

    assert isinstance(fetcher, HttpFetcher)
    assert fetcher.max_bytes == 3 * 1024 * 1024


def test_max_bytes_argument_replaces_the_instance_cap():
    def handler(request):
        return httpx.Response(200, content=b"x" * 5000, headers={"content-type": "text/plain"})

    fetcher = _fetcher(handler, max_bytes=1000)

    assert len(fetcher.fetch("https://docs.example.com/big", max_bytes=6000).content) == 5000
    with pytest.raises(FetchError) as excinfo:
        fetcher.fetch("https://docs.example.com/big", max_bytes=4999)
    assert excinfo.value.code == "too_large"
    with pytest.raises(FetchError):
        fetcher.fetch("https://docs.example.com/big")  # None keeps the instance cap
