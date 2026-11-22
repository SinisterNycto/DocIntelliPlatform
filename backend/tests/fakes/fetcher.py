from app.ports import FetchResult


class DictFetcher:
    """Fetcher backed by a dict: URL → FetchResult, or an exception to raise."""

    def __init__(self, pages: dict[str, FetchResult | Exception] | None = None):
        self.pages = dict(pages or {})
        self.requested: list[str] = []

    def fetch(self, url: str) -> FetchResult:
        self.requested.append(url)
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page
