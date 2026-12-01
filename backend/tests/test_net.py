import socket

import pytest

from app.core import net
from app.core.net import UnsafeURLError, assert_public_http_url, resolve_public_addresses


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://93.184.216.34/",
        "http://127.0.0.1/",
        "http://localhost/",
        "http://10.0.0.5/",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://0.0.0.0/",
        "http:///no-host",
        "http://93.184.216.34:99999/",
    ],
)
def test_rejects_unsafe(url):
    with pytest.raises(UnsafeURLError):
        assert_public_http_url(url)


def test_rejects_hostname_resolving_to_private(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", port))]

    monkeypatch.setattr(net.socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(UnsafeURLError):
        assert_public_http_url("https://docs.internal.example/")


def test_rejects_if_any_address_is_private(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", port)),
        ]

    monkeypatch.setattr(net.socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(UnsafeURLError):
        assert_public_http_url("https://mixed.example/")


def test_accepts_public_ip():
    assert_public_http_url("https://93.184.216.34/")


def test_resolve_returns_every_public_address_in_order(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:2800::1", port, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
        ]

    monkeypatch.setattr(net.socket, "getaddrinfo", fake_getaddrinfo)

    assert resolve_public_addresses("https://docs.example.com/") == [
        "2606:2800::1",
        "93.184.216.34",
    ]


def test_resolve_refuses_a_private_address(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", port))]

    monkeypatch.setattr(net.socket, "getaddrinfo", fake_getaddrinfo)

    with pytest.raises(UnsafeURLError):
        resolve_public_addresses("https://docs.example.com/")


def test_resolve_of_a_public_literal_is_that_literal():
    assert resolve_public_addresses("https://93.184.216.34/") == ["93.184.216.34"]
