"""WebPageConnector: Playwright rendering (via the existing Collector) + BeautifulSoup cleaning."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ...collector import Collector
from ...errors import Err, Ok, PageStatus
from ..clean import html_to_markdown
from ..models import CollectionStatus, RawDocument, SourceType, make_doc


class FetchTimeout(Exception):
    pass


@dataclass
class Fetched:
    status: int
    html: str


Fetcher = Callable[[str], Fetched]  # raises FetchTimeout; robots is checked by the connector, not the fetcher


def playwright_fetcher(collector: Collector) -> Fetcher:
    """Adapt the existing Collector (robots + delay + Chromium) to the Fetcher shape."""
    def fetch(url: str) -> Fetched:
        res = collector.collect(url)
        if isinstance(res, Ok):
            return Fetched(res.value.http_status, res.value.html)
        assert isinstance(res, Err)
        if res.kind == PageStatus.ROBOTS_BLOCKED:
            return Fetched(0, "")  # unreachable in practice: the connector checks robots first
        if res.reason.startswith("timeout"):
            raise FetchTimeout(res.reason)
        if res.kind == PageStatus.BLOCKED_BY_SITE:
            return Fetched(403, "")
        if res.reason.startswith("HTTP "):
            return Fetched(int(res.reason.split()[1]), "")
        return Fetched(0, "")
    return fetch


class WebPageConnector:
    source_type = SourceType.WEB_PAGE

    def __init__(self, fetch: Fetcher, robots, delay, source_type: SourceType = SourceType.WEB_PAGE):
        self.fetch, self.robots, self.delay = fetch, robots, delay
        self.source_type = source_type  # SITEMAP_PAGE reuses this connector

    def collect(self, competitor_id: int | str, target: str) -> RawDocument:
        def doc(status: CollectionStatus, **kw) -> RawDocument:
            return make_doc(competitor_id, self.source_type, target, status, **kw)

        if not self.robots.allowed(target):
            return doc(CollectionStatus.ROBOTS_DISALLOWED,
                       metadata={"reason": "disallowed by robots.txt (or robots.txt unreachable)"})
        self.delay.wait(target)
        try:
            got = self.fetch(target)
        except FetchTimeout as e:
            return doc(CollectionStatus.TIMEOUT, metadata={"reason": str(e)})
        except Exception as e:  # noqa: BLE001 - a fetcher bug must not take down a run
            return doc(CollectionStatus.PARSE_ERROR, metadata={"reason": f"fetch failed: {type(e).__name__}"})
        if got.status == 0 or got.status >= 400:
            return doc(CollectionStatus.HTTP_BLOCKED, http_status=got.status, metadata={"reason": f"HTTP {got.status}"})
        try:
            title, md = html_to_markdown(got.html)
        except Exception as e:  # noqa: BLE001
            return doc(CollectionStatus.PARSE_ERROR, raw=got.html, http_status=got.status,
                       metadata={"reason": f"parse failed: {type(e).__name__}"})
        if not md:
            return doc(CollectionStatus.PARSE_ERROR, raw=got.html, http_status=got.status, title=title,
                       metadata={"reason": "no content after cleaning"})
        return doc(CollectionStatus.FETCHED, raw=got.html, title=title, markdown=md, http_status=got.status)
