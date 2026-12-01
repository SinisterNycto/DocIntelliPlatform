from urllib.parse import urlsplit

import httpx
import pytest

from app.adapters.fetcher import HttpFetcher
from app.core.net import UnsafeURLError
from app.ports import FetchError, TransientError

PRIVATE_HOSTS = {"169.254.169.254", "localhost", "internal.corp"}


class Checker:
    """Stands in for the DNS-based SSRF guard: refuses a fixed set of hosts, records calls."""

    def __init__(self, addresses: list[str] | None = None):
        self.checked: list[str] = []
        self.addresses = addresses or ["93.184.216.34"]

    def __call__(self, url: str) -> list[str]:
        self.checked.append(url)
        if urlsplit(url).hostname in PRIVATE_HOSTS:
            raise UnsafeURLError("host resolves to a non-public address")
        return self.addresses


def _named(request: httpx.Request) -> str:
    """The URL as the page was asked for: the Host header, not the pinned address."""
    return f"{request.url.scheme}://{request.headers['host']}{request.url.raw_path.decode()}"


def _fetcher(handler, max_bytes: int = 1000, checker: Checker | None = None) -> HttpFetcher:
    return HttpFetcher(
        max_bytes=max_bytes,
        timeout_s=5,
        transport=httpx.MockTransport(handler),
        resolve=checker or Checker(),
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
        requests.append(_named(request))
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

    result = _fetcher(lambda request: hops[_named(request)], checker=checker).fetch(
        "https://a.example.com/1"
    )

    assert result.content == b"final"
    assert result.url == "https://b.example.com/3"
    assert checker.checked == list(hops)


def test_redirect_limit():
    requests = []

    def handler(request):
        requests.append(_named(request))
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


# --- pinning: the request goes to the address that passed the check ---


def _recording(responses=None):
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        if responses:
            return responses.pop(0)(request) if callable(responses[0]) else responses.pop(0)
        return httpx.Response(200, content=b"ok", headers={"content-type": "text/plain"})

    return seen, handler


def test_connects_to_the_checked_address_and_keeps_the_host_name():
    seen, handler = _recording()

    result = _fetcher(handler).fetch("https://docs.example.com:8443/a")

    request = seen[0]
    assert request.url.host == "93.184.216.34"
    assert request.headers["host"] == "docs.example.com:8443"
    assert request.extensions["sni_hostname"] == "docs.example.com"
    assert result.url == "https://docs.example.com:8443/a"


def test_default_port_is_left_out_of_the_host_header():
    seen, handler = _recording()

    _fetcher(handler).fetch("https://docs.example.com/a?q=1")

    assert seen[0].headers["host"] == "docs.example.com"
    assert seen[0].url.raw_path == b"/a?q=1"


def test_next_address_is_tried_when_connecting_fails():
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.host == "2606:2800::1":
            raise httpx.ConnectError("unreachable")
        return httpx.Response(200, content=b"ok", headers={"content-type": "text/plain"})

    fetcher = _fetcher(handler, checker=Checker(["2606:2800::1", "93.184.216.34"]))

    assert fetcher.fetch("https://docs.example.com/a").content == b"ok"
    assert [r.url.host for r in seen] == ["2606:2800::1", "93.184.216.34"]


def test_connect_timeout_also_moves_to_the_next_address():
    seen = []

    def handler(request):
        seen.append(request.url.host)
        if len(seen) == 1:
            raise httpx.ConnectTimeout("slow")
        return httpx.Response(200, content=b"ok", headers={"content-type": "text/plain"})

    _fetcher(handler, checker=Checker(["10.0.0.1", "93.184.216.34"])).fetch("https://a.example/")

    assert seen == ["10.0.0.1", "93.184.216.34"]


def test_every_address_failing_is_transient():
    seen = []

    def handler(request):
        seen.append(request.url.host)
        raise httpx.ConnectError("refused")

    fetcher = _fetcher(handler, checker=Checker(["2606:2800::1", "93.184.216.34"]))
    with pytest.raises(TransientError):
        fetcher.fetch("https://docs.example.com/a")

    assert seen == ["2606:2800::1", "93.184.216.34"]


def test_other_transport_errors_do_not_try_the_next_address():
    seen = []

    def handler(request):
        seen.append(request.url.host)
        raise httpx.ReadError("reset")

    fetcher = _fetcher(handler, checker=Checker(["2606:2800::1", "93.184.216.34"]))
    with pytest.raises(TransientError):
        fetcher.fetch("https://docs.example.com/a")

    assert seen == ["2606:2800::1"]


def test_relative_redirect_resolves_against_the_host_name_not_the_address():
    seen, handler = _recording([httpx.Response(302, headers={"location": "/next"})])

    result = _fetcher(handler).fetch("https://docs.example.com/start")

    assert result.url == "https://docs.example.com/next"
    assert [r.url.path for r in seen] == ["/start", "/next"]
    assert {r.headers["host"] for r in seen} == {"docs.example.com"}


def test_rebinding_between_check_and_connect_cannot_happen():
    seen, handler = _recording()
    checker = Checker()

    _fetcher(handler, checker=checker).fetch("https://docs.example.com/a")

    assert len(checker.checked) == 1  # one resolution per hop, and the request used its answer
    assert seen[0].url.host == checker.addresses[0]


def test_each_hop_resolves_and_pins_its_own_host():
    class PerHost(Checker):
        def __call__(self, url):
            super().__call__(url)
            return {"a.example.com": ["93.184.216.34"], "b.example.com": ["93.184.216.35"]}[
                urlsplit(url).hostname
            ]

    seen, handler = _recording(
        [httpx.Response(301, headers={"location": "https://b.example.com/x"})]
    )

    _fetcher(handler, checker=PerHost()).fetch("https://a.example.com/start")

    assert [(r.url.host, r.headers["host"]) for r in seen] == [
        ("93.184.216.34", "a.example.com"),
        ("93.184.216.35", "b.example.com"),
    ]


def test_non_ascii_host_is_sent_as_idna():
    seen, handler = _recording()

    _fetcher(handler).fetch("https://b\u00fccher.example/a")

    assert seen[0].extensions["sni_hostname"] == "xn--bcher-kva.example"
    assert seen[0].headers["host"] == "xn--bcher-kva.example"


def test_ipv6_literal_url_keeps_brackets_in_the_host_header():
    seen, handler = _recording()

    _fetcher(handler, checker=Checker(["2606:2800::1"])).fetch("https://[2606:2800::1]/a")

    assert seen[0].headers["host"] == "[2606:2800::1]"
    assert seen[0].url.host == "2606:2800::1"


def test_client_ignores_the_environment_and_never_reuses_connections(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")

    fetcher = HttpFetcher(max_bytes=10, timeout_s=5)

    assert fetcher._client.trust_env is False
    assert fetcher._client._transport._pool._max_keepalive_connections == 0


# --- a real TLS socket: the certificate is checked against the name, not the address ---


@pytest.fixture
def tls_server(tmp_path):
    import datetime
    import ssl
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "pinned.test")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("pinned.test")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )

    hosts: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hosts.append(self.headers["Host"])
            body = b"hello"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    client_context = ssl.create_default_context(cafile=str(cert_file))
    yield server.server_address[1], client_context, hosts
    server.shutdown()
    server.server_close()


def test_real_connection_to_the_pinned_address_verifies_the_certificate_for_the_name(tls_server):
    port, client_context, hosts = tls_server
    fetcher = HttpFetcher(
        max_bytes=1000,
        timeout_s=5,
        transport=httpx.HTTPTransport(verify=client_context),
        resolve=Checker(["127.0.0.1"]),
    )

    result = fetcher.fetch(f"https://pinned.test:{port}/page")

    assert result.content == b"hello"
    assert result.url == f"https://pinned.test:{port}/page"
    assert hosts == [f"pinned.test:{port}"]


def test_real_connection_fails_verification_when_the_name_does_not_match(tls_server):
    port, client_context, hosts = tls_server
    fetcher = HttpFetcher(
        max_bytes=1000,
        timeout_s=5,
        transport=httpx.HTTPTransport(verify=client_context),
        resolve=Checker(["127.0.0.1"]),
    )

    with pytest.raises(TransientError, match="(?i)certificate"):
        fetcher.fetch(f"https://other.test:{port}/page")

    assert hosts == []
