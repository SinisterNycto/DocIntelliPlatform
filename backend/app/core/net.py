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


def resolve_public_addresses(url: str) -> list[str]:
    """Return the addresses `url`'s host resolves to, raising UnsafeURLError unless the URL is
    http(s) and every one of them is public.

    Blocking (does DNS); call it via `asyncio.to_thread` from async code. A caller that goes
    on to connect must connect to one of these addresses, not resolve the name again: DNS can
    change between a check and a later connection.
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

    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses or not all(_is_public(address) for address in addresses):
        raise UnsafeURLError("host resolves to a non-public address")
    return addresses


def assert_public_http_url(url: str) -> None:
    """Raise UnsafeURLError unless `url` is http(s) and every address it resolves to is public.

    A check only: it does not stop the name resolving differently later. Fetchers use
    `resolve_public_addresses` and connect to the result.
    """
    resolve_public_addresses(url)
