"""Whole-site crawl: discover a site's pages from its sitemap (architecture.md §5).

The site is untrusted, so: every request goes through the SSRF-checking fetcher and the shared
per-host throttle; sitemaps are size-capped (also once gunzipped) and refused if they carry a
DTD or entity declarations; and pages are kept only on the root's own host, within the page cap,
the optional path prefix and what robots.txt allows.
"""

import re
import zlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal
from urllib.parse import urldefrag, urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from app.core.config import settings
from app.core.net import UnsafeURLError
from app.ports import Fetcher, FetchError, HostThrottle
from app.sources.sync import Discovery, Planned, SyncError

if TYPE_CHECKING:
    from app.api.responses import SitemapSourceConfig

USER_AGENT = "DocIntelliBot"  # the product token robots.txt rules are matched against
ROBOTS_MAX_BYTES = 512 * 1024
MAX_INDEX_DEPTH = 2  # a sitemap index may list sitemaps, but those may not list more
_GUNZIP_STEP = 256 * 1024
_DECLARED_ENCODING = re.compile(rb"^\s*<\?xml[^>]*?encoding\s*=\s*[\"']([^\"']+)[\"']", re.I)
_ASCII_SAFE_ENCODINGS = {"utf-8", "utf8", "us-ascii", "ascii", "iso-8859-1", "latin-1", "latin1"}
_DTD = re.compile(rb"<!\s*(doctype|entity)", re.I)


@dataclass(frozen=True)
class Robots:
    """What robots.txt allows. `parser` is None when the site has none (everything is allowed)."""

    parser: RobotFileParser | None
    crawl_delay_s: float
    sitemaps: list[str] = field(default_factory=list)

    def can_fetch(self, url: str) -> bool:
        return self.parser is None or self.parser.can_fetch(USER_AGENT, url)


def _clamped_delay(asked: float | None) -> float:
    return min(max(asked or 0.0, settings.CRAWL_DELAY_S), settings.CRAWL_MAX_DELAY_S)


def load_robots(fetcher: Fetcher, origin: str) -> Robots:
    """The site's robots.txt. A 4xx means there is none (allow all); a transient failure
    propagates so the run retries; anything else fails the run rather than crawling blind."""
    try:
        result = fetcher.fetch(f"{origin}/robots.txt", max_bytes=ROBOTS_MAX_BYTES)
    except FetchError as exc:
        if exc.code.startswith("http_4"):
            return Robots(None, _clamped_delay(None))
        raise SyncError("robots_unavailable", f"robots.txt could not be read ({exc.code})") from exc
    parser = RobotFileParser()
    lines = result.content.decode("utf-8", errors="replace").splitlines()
    parser.parse(lines)
    delay = _crawl_delay(lines)
    return Robots(parser, _clamped_delay(delay), [*(parser.site_maps() or [])])


def _crawl_delay(lines: list[str]) -> float | None:
    """The Crawl-delay of the robots.txt group that applies to us, decimals included (the
    standard library's parser only reads whole numbers). Our own group beats the `*` group."""
    ours: float | None = None
    anyone: float | None = None
    agents: list[str] = []
    in_rules = False  # a rule line ends the group's user-agent list
    for raw in lines:
        field, _, value = raw.split("#", 1)[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value.lower())
        elif field in ("allow", "disallow", "crawl-delay", "request-rate"):
            in_rules = True
            if field == "crawl-delay":
                try:
                    delay = float(value)
                except ValueError:
                    continue
                if delay < 0 or delay != delay:
                    continue
                if "*" in agents and anyone is None:
                    anyone = delay
                if any(a != "*" and a in USER_AGENT.lower() for a in agents) and ours is None:
                    ours = delay
    return ours if ours is not None else anyone


def _gunzip(data: bytes, cap: int) -> bytes:
    """Decompress a gzip stream, stopping as soon as the output passes `cap` bytes."""
    inflater = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
    out = bytearray()
    pending = data
    try:
        while True:
            piece = inflater.decompress(pending, _GUNZIP_STEP)
            out += piece
            if len(out) > cap:
                raise SyncError("sitemap_too_large", "the sitemap is too large once unzipped")
            pending = inflater.unconsumed_tail
            if inflater.eof or (not piece and not pending):
                return bytes(out)
    except zlib.error as exc:
        raise SyncError("sitemap_invalid", "the sitemap is not valid gzip") from exc


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_sitemap(data: bytes) -> tuple[Literal["urlset", "sitemapindex"], list[str]]:
    """The kind of sitemap and its `<loc>` URLs (those of its direct `<url>`/`<sitemap>` entries,
    not extension elements such as image locations)."""
    cap = settings.SITEMAP_MAX_MB * 1024 * 1024
    if data.startswith(b"\x1f\x8b"):
        data = _gunzip(data, cap)
    elif len(data) > cap:
        raise SyncError("sitemap_too_large", "the sitemap is too large")

    # Text is only scanned for a DTD in ASCII-compatible encodings, so refuse the rest.
    declared = _DECLARED_ENCODING.match(data[:512])
    if (
        b"\x00" in data[:4]
        or data[:2] in (b"\xff\xfe", b"\xfe\xff")
        or (
            declared
            and declared.group(1).decode("ascii", "replace").lower() not in _ASCII_SAFE_ENCODINGS
        )
    ):
        raise SyncError("sitemap_invalid", "the sitemap uses an unsupported encoding")
    if _DTD.search(data):
        raise SyncError("sitemap_invalid", "the sitemap declares a DTD or entities")
    try:
        root = ElementTree.fromstring(data)  # noqa: S314 (DTDs and entities refused above)
    except (ElementTree.ParseError, ValueError) as exc:
        raise SyncError("sitemap_invalid", "the sitemap is not valid XML") from exc
    kind = _local(root.tag)
    if kind not in ("urlset", "sitemapindex"):
        raise SyncError("sitemap_invalid", "the file is not a sitemap")
    locs = []
    for entry in root:
        for child in entry:
            if _local(child.tag) == "loc" and child.text and child.text.strip():
                locs.append(child.text.strip())
                break
    return kind, locs  # type: ignore[return-value]


def _origin(parts) -> tuple[str, str, int]:
    """(scheme, host, effective port) of a split URL; ValueError for a malformed one."""
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return parts.scheme, (parts.hostname or "").lower(), port


def _keep(url: str, root: tuple[str, str, int], prefix: str | None, robots: Robots) -> str | None:
    """`url` without its fragment when it is a page this crawl should take, else None."""
    url = urldefrag(url)[0]
    try:
        parts = urlsplit(url)
        same_site = _origin(parts) == root
    except ValueError:
        return None
    if not same_site or parts.username or parts.password:
        return None
    if prefix and not (parts.path or "/").startswith(prefix):
        return None
    return url if robots.can_fetch(url) else None


def _same_origin(url: str, root: tuple[str, str, int]) -> bool:
    """Whether `url` is on the root's scheme, host and port (a malformed URL is not)."""
    try:
        parts = urlsplit(url)
        return _origin(parts) == root and not (parts.username or parts.password)
    except ValueError:
        return False


def discover(
    fetcher: Fetcher, throttle: HostThrottle, config: "SitemapSourceConfig", max_pages: int
) -> Discovery:
    """The pages of the site at `config.url`, breadth first through its sitemap(s).

    A root sitemap that can't be read fails the run (`SyncError`); problems with the rest are
    noted in `errors`, which tells the sync the list may be incomplete.
    """
    root_parts = urlsplit(config.url)
    root = _origin(root_parts)
    host = root[1]
    origin = f"{root_parts.scheme}://{root_parts.netloc}"
    sitemap_cap = settings.SITEMAP_MAX_MB * 1024 * 1024
    errors: list[str] = []

    def polite_fetch(url: str, delay: float, max_bytes: int):
        throttle.wait(host, delay)
        return fetcher.fetch(url, max_bytes=max_bytes)

    try:
        throttle.wait(host, _clamped_delay(None))
        robots = load_robots(fetcher, origin)
    except UnsafeURLError as exc:
        raise SyncError("unsafe_url", "the site is not a public http(s) address") from exc
    delay = robots.crawl_delay_s

    path = root_parts.path.lower()
    if path.endswith((".xml", ".xml.gz")):
        starts = [config.url]
    else:
        starts = [u for u in robots.sitemaps if _same_origin(u, root)] or [f"{origin}/sitemap.xml"]

    frontier = [(url, 1) for url in dict.fromkeys(starts)]
    seen = set(starts)
    fetched = 0
    items: list[Planned] = []
    kept: set[str] = set()
    is_root = True

    while frontier and len(items) < max_pages:
        url, depth = frontier.pop(0)
        if fetched >= settings.SITEMAP_MAX_FILES:
            errors.append(
                f"more than {settings.SITEMAP_MAX_FILES} sitemap files; the rest were skipped"
            )
            break
        fetched += 1
        try:
            result = polite_fetch(url, delay, sitemap_cap)
            kind, locs = parse_sitemap(result.content)
        except UnsafeURLError as exc:
            if is_root:
                raise SyncError(
                    "unsafe_url", "the sitemap is not a public http(s) address"
                ) from exc
            errors.append(f"sitemap {url} is not a public address")
            continue
        except FetchError as exc:
            if is_root:
                code = (
                    "sitemap_not_found" if exc.code.startswith("http_4") else "sitemap_unreadable"
                )
                raise SyncError(code, f"the sitemap could not be read ({exc.code})") from exc
            errors.append(f"sitemap {url} could not be read ({exc.code})")
            continue
        except SyncError as exc:
            if is_root:
                raise
            errors.append(f"sitemap {url} was skipped ({exc.code})")
            continue
        finally:
            is_root = False

        if kind == "sitemapindex":
            if depth >= MAX_INDEX_DEPTH:
                errors.append(f"sitemap index {url} is nested too deep and was ignored")
                continue
            for child in locs:
                if child in seen:
                    continue
                seen.add(child)
                if not _same_origin(child, root):
                    errors.append(
                        f"sitemap {child} is not on the site's own origin and was skipped"
                    )
                    continue
                frontier.append((child, depth + 1))
            continue

        for loc in locs:
            page_url = _keep(loc, root, config.path_prefix, robots)
            if page_url and page_url not in kept:
                kept.add(page_url)
                items.append(
                    Planned(uri=page_url, filename=page_url, kind="url", crawl_delay_s=delay)
                )
                if len(items) >= max_pages:
                    break
    return Discovery(items, errors)
