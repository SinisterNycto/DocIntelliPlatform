from app.ports import FetchResult


class DictFetcher:
    """Fetcher backed by a dict: URL → FetchResult, or an exception to raise."""

    def __init__(self, pages: dict[str, FetchResult | Exception] | None = None):
        self.pages = dict(pages or {})
        self.requested: list[str] = []
        self.limits: list[int | None] = []  # the `max_bytes` of each call, in request order

    def fetch(self, url: str, max_bytes: int | None = None) -> FetchResult:
        self.requested.append(url)
        self.limits.append(max_bytes)
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page
