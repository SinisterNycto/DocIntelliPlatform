"""Sitemap discovery: robots.txt, parsing, the crawl frontier and its limits."""

import gzip
from urllib.parse import urlsplit

import httpx
import pytest

from app.adapters.fetcher import HttpFetcher
from app.api.responses import SitemapSourceConfig
from app.core.config import settings
from app.core.net import UnsafeURLError
from app.ports import FetchError, FetchResult, TransientError
from app.sources import sitemap
from app.sources.sync import SyncError
from tests.fakes.fetcher import DictFetcher
from tests.fakes.throttle import RecordingThrottle

ORIGIN = "https://docs.example.com"
SITEMAP = f"{ORIGIN}/sitemap.xml"
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def xml(root: str, *locs: str, ns: str | None = NS, extra: str = "") -> bytes:
    child = "url" if root == "urlset" else "sitemap"
    inner = "".join(f"<{child}><loc>{u}</loc></{child}>" for u in locs)
    ns_attr = f' xmlns="{ns}"' if ns else ""
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><{root}{ns_attr}>{extra}{inner}</{root}>'.encode()
    )


def urlset(*locs: str, **kw) -> bytes:
    return xml("urlset", *locs, **kw)


def index(*locs: str, **kw) -> bytes:
    return xml("sitemapindex", *locs, **kw)


def ok(url: str, body: bytes, content_type="application/xml") -> FetchResult:
    return FetchResult(url, body, content_type)


def not_found() -> FetchError:
    return FetchError("http_404", "server answered 404")


def site(pages: dict[str, bytes | Exception], robots: bytes | Exception | None = None):
    """A fetcher serving `pages` (URL → XML bytes or an error) and `robots` (default: a 404)."""
    served: dict[str, FetchResult | Exception] = {}
    for url, body in pages.items():
        served[url] = body if isinstance(body, Exception) else ok(url, body)
    robots = not_found() if robots is None else robots
    served[f"{ORIGIN}/robots.txt"] = (
        robots
        if isinstance(robots, Exception)
        else ok(f"{ORIGIN}/robots.txt", robots, "text/plain")
    )
    return DictFetcher(served)


def run(fetcher, url=SITEMAP, max_pages=200, path_prefix=None):
    throttle = RecordingThrottle()
    config = SitemapSourceConfig(
        type="sitemap", url=url, max_pages=max_pages, path_prefix=path_prefix
    )
    return sitemap.discover(fetcher, throttle, config, max_pages), throttle


def uris(discovery) -> list[str]:
    return [item.uri for item in discovery.items]


def page(n) -> str:
    return f"{ORIGIN}/p{n}"


# --- robots.txt ---


def load(fetcher):
    return sitemap.load_robots(fetcher, ORIGIN)


def test_robots_404_allows_all():
    robots = load(site({}, robots=not_found()))

    assert robots.can_fetch(f"{ORIGIN}/anything") and robots.sitemaps == []
    assert robots.crawl_delay_s == settings.CRAWL_DELAY_S


def test_robots_other_4xx_allows_all():
    assert load(site({}, robots=FetchError("http_403", "no"))).can_fetch(f"{ORIGIN}/x")


def test_robots_5xx_is_transient():
    with pytest.raises(TransientError):
        load(site({}, robots=TransientError("server answered 503")))


def test_robots_unreadable_fails_the_run():
    with pytest.raises(SyncError) as exc:
        load(site({}, robots=FetchError("too_large", "big")))
    assert exc.value.code == "robots_unavailable"


def test_disallow_filters_urls():
    robots = b"User-agent: *\nDisallow: /private/\nSitemap: https://docs.example.com/map.xml\n"
    fetcher = site({SITEMAP: urlset(page(1), f"{ORIGIN}/private/secret", page(2))}, robots=robots)

    discovery, _ = run(fetcher)

    assert uris(discovery) == [page(1), page(2)]


def test_our_own_user_agent_rules_apply():
    robots = b"User-agent: DocIntelliBot\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    fetcher = site({SITEMAP: urlset(page(1))}, robots=robots)

    assert uris(run(fetcher)[0]) == []


@pytest.mark.parametrize(
    ("robots", "expected"),
    [
        (b"User-agent: *\nCrawl-delay: 60\n", 10.0),
        (b"User-agent: *\nCrawl-delay: 5\n", 5.0),
        (b"User-agent: *\nCrawl-delay: 5.5\n", 5.5),
        (b"User-agent: *\nCrawl-delay: 0.5\n", 1.0),  # below our own floor
        (b"User-agent: *\nCrawl-delay: 99.5\n", 10.0),
        (b"User-agent: *\nCrawl-delay: soon\n", 1.0),
        (b"User-agent: *\nCrawl-delay: 2\n\nUser-agent: DocIntelliBot\nCrawl-delay: 7.5\n", 7.5),
        (b"User-agent: OtherBot\nCrawl-delay: 9\n\nUser-agent: *\nCrawl-delay: 3.5\n", 3.5),
        (b"User-agent: OtherBot\nUser-agent: DocIntelliBot\nCrawl-delay: 4.5 # polite\n", 4.5),
        (b"User-agent: *\nCrawl-delay: 0\n", 1.0),
        (b"User-agent: *\nDisallow: /x\n", 1.0),
        (None, 1.0),
    ],
)
def test_crawl_delay_clamped(robots, expected):
    assert load(site({}, robots=robots)).crawl_delay_s == expected


def test_crawl_delay_reaches_every_item():
    fetcher = site({SITEMAP: urlset(page(1), page(2))}, robots=b"User-agent: *\nCrawl-delay: 3\n")

    discovery, _ = run(fetcher)

    assert [i.crawl_delay_s for i in discovery.items] == [3.0, 3.0]
    assert discovery.items[0].kind == "url" and discovery.items[0].filename == page(1)


# --- parsing ---


def test_urlset_and_index_parsed_namespace_agnostic():
    for ns in (NS, None, "http://example.com/other"):
        assert sitemap.parse_sitemap(urlset("https://a/1", "https://a/2", ns=ns)) == (
            "urlset",
            ["https://a/1", "https://a/2"],
        )
        assert sitemap.parse_sitemap(index("https://a/s.xml", ns=ns)) == (
            "sitemapindex",
            ["https://a/s.xml"],
        )


def test_extension_elements_are_not_page_urls():
    extra = (
        '<url xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">'
        "<loc>https://a/1</loc><image:image><image:loc>https://a/img.png</image:loc>"
        "</image:image></url>"
    )
    data = f'<urlset xmlns="{NS}">{extra}</urlset>'.encode()

    assert sitemap.parse_sitemap(data) == ("urlset", ["https://a/1"])


def test_gzip_sitemap():
    data = gzip.compress(urlset("https://a/1"))

    assert sitemap.parse_sitemap(data) == ("urlset", ["https://a/1"])


def test_gzip_bomb_rejected(monkeypatch):
    monkeypatch.setattr(settings, "SITEMAP_MAX_MB", 1)
    bomb = gzip.compress(b"<urlset>" + b"a" * (8 * 1024 * 1024) + b"</urlset>")
    assert len(bomb) < 100_000  # small on the wire, huge once inflated

    with pytest.raises(SyncError) as exc:
        sitemap.parse_sitemap(bomb)

    assert exc.value.code == "sitemap_too_large"


def test_plain_oversized_sitemap_rejected(monkeypatch):
    monkeypatch.setattr(settings, "SITEMAP_MAX_MB", 1)

    with pytest.raises(SyncError) as exc:
        sitemap.parse_sitemap(b"<urlset>" + b" " * (1024 * 1024) + b"</urlset>")

    assert exc.value.code == "sitemap_too_large"


@pytest.mark.parametrize(
    "prolog",
    [
        '<!DOCTYPE urlset [<!ENTITY x "y">]>',
        "<!doctype urlset>",
        '<!ENTITY lol "lol">',
        '<!DOCTYPE foo SYSTEM "file:///etc/passwd">',
    ],
)
def test_doctype_or_entity_rejected(prolog):
    data = f'<?xml version="1.0"?>{prolog}<urlset><url><loc>https://a/1</loc></url></urlset>'

    with pytest.raises(SyncError) as exc:
        sitemap.parse_sitemap(data.encode())

    assert exc.value.code == "sitemap_invalid"


def test_doctype_inside_gzip_rejected():
    data = gzip.compress(b'<!DOCTYPE urlset [<!ENTITY a "b">]><urlset/>')

    with pytest.raises(SyncError) as exc:
        sitemap.parse_sitemap(data)

    assert exc.value.code == "sitemap_invalid"


def test_utf16_cannot_hide_a_doctype():
    data = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE a [<!ENTITY b "c">]><urlset/>'

    with pytest.raises(SyncError) as exc:
        sitemap.parse_sitemap(data.encode("utf-16"))

    assert exc.value.code == "sitemap_invalid"


@pytest.mark.parametrize(
    "data", [b"not xml at all", b"<html><body/></html>", b"<urlset><url>", b"", b"\x1f\x8bjunk"]
)
def test_malformed_or_foreign_xml_rejected(data):
    with pytest.raises(SyncError) as exc:
        sitemap.parse_sitemap(data)

    assert exc.value.code == "sitemap_invalid"


# --- discovery ---


def test_discovers_pages_of_a_sitemap():
    discovery, _ = run(site({SITEMAP: urlset(page(1), page(2))}))

    assert uris(discovery) == [page(1), page(2)] and discovery.errors == []


def test_index_is_followed_to_its_sitemaps():
    fetcher = site(
        {
            SITEMAP: index(f"{ORIGIN}/a.xml", f"{ORIGIN}/b.xml"),
            f"{ORIGIN}/a.xml": urlset(page(1)),
            f"{ORIGIN}/b.xml": urlset(page(2)),
        }
    )

    discovery, _ = run(fetcher)

    assert uris(discovery) == [page(1), page(2)] and discovery.errors == []


def test_nested_index_depth_capped():
    fetcher = site(
        {
            SITEMAP: index(f"{ORIGIN}/a.xml", f"{ORIGIN}/b.xml"),
            f"{ORIGIN}/a.xml": index(f"{ORIGIN}/deep.xml"),
            f"{ORIGIN}/b.xml": urlset(page(2)),
            f"{ORIGIN}/deep.xml": urlset(page(9)),
        }
    )

    discovery, _ = run(fetcher)

    assert uris(discovery) == [page(2)]
    assert f"{ORIGIN}/deep.xml" not in fetcher.requested
    assert any("a.xml" in e for e in discovery.errors)


def test_sitemap_file_cap(monkeypatch):
    monkeypatch.setattr(settings, "SITEMAP_MAX_FILES", 3)
    children = {f"{ORIGIN}/s{n}.xml": urlset(page(n)) for n in range(6)}
    fetcher = site({SITEMAP: index(*children), **children})

    discovery, _ = run(fetcher)

    sitemap_requests = [u for u in fetcher.requested if u.endswith(".xml")]
    assert len(sitemap_requests) == 3  # the index and two of its sitemaps
    assert uris(discovery) == [page(0), page(1)]
    assert discovery.errors  # the list is incomplete, so a removal must not trust it


def test_sitemap_cycle_is_fetched_once():
    fetcher = site(
        {
            SITEMAP: index(f"{ORIGIN}/a.xml", f"{ORIGIN}/a.xml", SITEMAP),
            f"{ORIGIN}/a.xml": urlset(page(1)),
        }
    )

    discovery, _ = run(fetcher)

    assert uris(discovery) == [page(1)]
    assert fetcher.requested.count(f"{ORIGIN}/a.xml") == 1


def test_off_host_and_other_port_dropped():
    locs = [
        page(1),
        "https://evil.example.org/p2",
        "http://docs.example.com/p3",  # another scheme (and port)
        "https://docs.example.com:8443/p4",
        "https://DOCS.example.com/p5",  # host compare ignores case
        "https://docs.example.com:443/p6",  # the default port, spelled out
        "ftp://docs.example.com/p7",
        "https://docs.example.com.evil.net/p8",
        "https://user@docs.example.com/p9",
    ]
    fetcher = site({SITEMAP: urlset(*locs)})

    discovery, _ = run(fetcher)

    assert uris(discovery) == [
        page(1),
        "https://DOCS.example.com/p5",
        "https://docs.example.com:443/p6",
    ]


def test_other_port_root_only_matches_itself():
    root = "https://docs.example.com:8443/sitemap.xml"
    fetcher = DictFetcher(
        {
            "https://docs.example.com:8443/robots.txt": not_found(),
            root: ok(root, urlset(page(1), "https://docs.example.com:8443/p2")),
        }
    )
    config = SitemapSourceConfig(type="sitemap", url=root, max_pages=10, path_prefix=None)

    discovery = sitemap.discover(fetcher, RecordingThrottle(), config, 10)

    assert uris(discovery) == ["https://docs.example.com:8443/p2"]


def test_fragment_and_duplicate_dedup():
    fetcher = site({SITEMAP: urlset(page(1), f"{page(1)}#intro", f"{page(1)}#usage", page(2))})

    discovery, _ = run(fetcher)

    assert uris(discovery) == [page(1), page(2)]


def test_path_prefix():
    fetcher = site(
        {SITEMAP: urlset(f"{ORIGIN}/docs/a", f"{ORIGIN}/docs/b/c", f"{ORIGIN}/blog/x", page(1))}
    )

    discovery, _ = run(fetcher, path_prefix="/docs/")

    assert uris(discovery) == [f"{ORIGIN}/docs/a", f"{ORIGIN}/docs/b/c"]


def test_page_cap():
    fetcher = site({SITEMAP: urlset(*(page(n) for n in range(10)))})

    discovery, _ = run(fetcher, max_pages=4)

    assert uris(discovery) == [page(n) for n in range(4)]


def test_page_cap_stops_fetching_more_sitemaps():
    fetcher = site(
        {
            SITEMAP: index(f"{ORIGIN}/a.xml", f"{ORIGIN}/b.xml"),
            f"{ORIGIN}/a.xml": urlset(page(1), page(2)),
            f"{ORIGIN}/b.xml": urlset(page(3)),
        }
    )

    discovery, _ = run(fetcher, max_pages=2)

    assert uris(discovery) == [page(1), page(2)]
    assert f"{ORIGIN}/b.xml" not in fetcher.requested


def test_sitemap_from_robots_then_default():
    robots = f"User-agent: *\nSitemap: {ORIGIN}/maps/one.xml\nSitemap: https://other.org/x.xml\n"
    fetcher = site({f"{ORIGIN}/maps/one.xml": urlset(page(1))}, robots=robots.encode())

    discovery, _ = run(fetcher, url=f"{ORIGIN}/docs/")

    assert uris(discovery) == [page(1)]
    assert "https://other.org/x.xml" not in fetcher.requested

    fetcher = site({SITEMAP: urlset(page(2))})
    discovery, _ = run(fetcher, url=f"{ORIGIN}/docs/")
    assert uris(discovery) == [page(2)]
    assert fetcher.requested[-1] == SITEMAP


def test_gz_url_is_the_sitemap_itself():
    url = f"{ORIGIN}/sitemap.xml.gz"
    fetcher = site({url: gzip.compress(urlset(page(1)))})

    discovery, _ = run(fetcher, url=url)

    assert uris(discovery) == [page(1)]
    assert f"{ORIGIN}/sitemap.xml" not in fetcher.requested


def test_sitemap_fetches_use_the_sitemap_size_cap():
    fetcher = site({SITEMAP: urlset(page(1))})

    run(fetcher)

    assert fetcher.limits[-1] == settings.SITEMAP_MAX_MB * 1024 * 1024


def test_every_fetch_is_throttled():
    fetcher = site(
        {
            SITEMAP: index(f"{ORIGIN}/a.xml", f"{ORIGIN}/b.xml"),
            f"{ORIGIN}/a.xml": urlset(page(1)),
            f"{ORIGIN}/b.xml": urlset(page(2)),
        },
        robots=b"User-agent: *\nCrawl-delay: 4\n",
    )

    _, throttle = run(fetcher)

    assert len(throttle.waits) == len(fetcher.requested) == 4  # robots + index + two sitemaps
    assert {host for host, _ in throttle.waits} == {"docs.example.com"}
    # robots.txt is fetched before its own Crawl-delay is known; everything after honours it.
    assert [interval for _, interval in throttle.waits] == [1.0, 4.0, 4.0, 4.0]


def test_missing_root_sitemap_fails_the_run():
    with pytest.raises(SyncError) as exc:
        run(site({SITEMAP: not_found()}))

    assert exc.value.code == "sitemap_not_found"


def test_invalid_root_sitemap_fails_the_run():
    with pytest.raises(SyncError) as exc:
        run(site({SITEMAP: b"<html/>"}))

    assert exc.value.code == "sitemap_invalid"


def test_transient_error_on_a_sitemap_propagates():
    with pytest.raises(TransientError):
        run(site({SITEMAP: TransientError("503")}))


def test_a_broken_child_sitemap_is_noted_not_fatal():
    fetcher = site(
        {
            SITEMAP: index(f"{ORIGIN}/a.xml", f"{ORIGIN}/b.xml"),
            f"{ORIGIN}/a.xml": b"<html/>",
            f"{ORIGIN}/b.xml": urlset(page(2)),
        }
    )

    discovery, _ = run(fetcher)

    assert uris(discovery) == [page(2)]
    assert any("a.xml" in e for e in discovery.errors)  # so a re-sync won't trust its absences


def test_off_host_child_sitemap_is_not_fetched():
    fetcher = site({SITEMAP: index("https://evil.example.org/s.xml", f"{ORIGIN}/a.xml")})
    fetcher.pages[f"{ORIGIN}/a.xml"] = ok(f"{ORIGIN}/a.xml", urlset(page(1)))

    discovery, _ = run(fetcher)

    assert uris(discovery) == [page(1)]
    assert "https://evil.example.org/s.xml" not in fetcher.requested
    assert discovery.errors


@pytest.mark.parametrize(
    "child",
    [
        "https://docs.example.com:8443/x.xml",  # another port on the same host
        "http://docs.example.com/x.xml",  # another scheme
        "https://user:pw@docs.example.com/x.xml",
    ],
)
def test_child_sitemap_on_another_origin_is_not_fetched(child):
    fetcher = site({SITEMAP: index(child, f"{ORIGIN}/a.xml")})
    fetcher.pages[f"{ORIGIN}/a.xml"] = ok(f"{ORIGIN}/a.xml", urlset(page(1)))

    discovery, _ = run(fetcher)

    assert uris(discovery) == [page(1)]
    assert child not in fetcher.requested
    assert discovery.errors


def test_robots_sitemap_lines_must_match_the_origin():
    robots = (
        "User-agent: *\n"
        f"Sitemap: {ORIGIN}:8443/other.xml\n"
        f"Sitemap: http://docs.example.com/plain.xml\n"
        f"Sitemap: {ORIGIN}/ok.xml\n"
    )
    fetcher = site({f"{ORIGIN}/ok.xml": urlset(page(1))}, robots=robots.encode())

    discovery, _ = run(fetcher, url=f"{ORIGIN}/docs/")

    assert uris(discovery) == [page(1)]
    assert fetcher.requested[1:] == [f"{ORIGIN}/ok.xml"]  # robots.txt, then only the match


def test_robots_sitemaps_all_on_other_origins_fall_back_to_default():
    robots = f"User-agent: *\nSitemap: {ORIGIN}:8443/other.xml\n"
    fetcher = site({SITEMAP: urlset(page(1))}, robots=robots.encode())

    assert uris(run(fetcher, url=f"{ORIGIN}/docs/")[0]) == [page(1)]
    assert fetcher.requested[1:] == [SITEMAP]


# --- SSRF: the real fetcher with a guard that refuses one host ---


class Guard:
    def __call__(self, url: str) -> list[str]:
        if urlsplit(url).hostname in {"internal.corp", "169.254.169.254"}:
            raise UnsafeURLError("host resolves to a non-public address")
        return ["93.184.216.34"]


def real_fetcher(handler) -> HttpFetcher:
    return HttpFetcher(
        max_bytes=1000,
        timeout_s=5,
        transport=httpx.MockTransport(handler),
        resolve=Guard(),
    )


def config_for(url: str) -> SitemapSourceConfig:
    return SitemapSourceConfig(type="sitemap", url=url, max_pages=10, path_prefix=None)


def test_sitemap_on_private_address_fails_the_discovery():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, content=urlset("https://internal.corp/p1"))

    with pytest.raises(SyncError) as exc:
        sitemap.discover(
            real_fetcher(handler),
            RecordingThrottle(),
            config_for("https://internal.corp/sitemap.xml"),
            10,
        )

    assert exc.value.code == "unsafe_url" and seen == []


def test_sitemap_redirecting_to_a_private_address_fails_the_discovery():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})

    with pytest.raises(SyncError) as exc:
        sitemap.discover(
            real_fetcher(handler),
            RecordingThrottle(),
            config_for(SITEMAP),
            10,
        )

    assert exc.value.code == "unsafe_url"
    assert all("169.254" not in u for u in seen)
