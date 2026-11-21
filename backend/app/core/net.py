"""SSRF guard for user-supplied URLs."""

import ipaddress
import socket
from urllib.parse import urlsplit


class UnsafeURLError(ValueError):
    """The URL is not a public http(s) address."""


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def assert_public_http_url(url: str) -> None:
    """Raise UnsafeURLError unless `url` is http(s) and every address it resolves to is public.

    Blocking (does DNS); call it via `asyncio.to_thread` from async code. Re-check right
    before fetching, since DNS can change between this check and the request.
    """
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError("malformed url") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeURLError("only http(s) urls with a host are allowed")

    default_port = 443 if parts.scheme == "https" else 80
    try:
        infos = socket.getaddrinfo(parts.hostname, port or default_port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise UnsafeURLError("host does not resolve") from exc

    if not infos or not all(_is_public(info[4][0]) for info in infos):
        raise UnsafeURLError("host resolves to a non-public address")
