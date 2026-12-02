"""RssChangelogConnector: RSS 2.0 / Atom feeds and hosted changelog pages (Canny, Headway, Beamer, GitHub releases)."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

import httpx

from ..clean import html_to_markdown
from ..models import CollectionStatus, RawDocument, SourceType, make_doc
from ..net import polite_get

PLATFORMS = (("canny.io", "canny"), ("headwayapp.co", "headway"), ("beamer.io", "beamer"),
             ("getbeamer.com", "beamer"), ("github.com", "github"))
_GH_RELEASES = re.compile(r"^(https://github\.com/[^/]+/[^/]+)/releases/?$")


def platform_of(url: str) -> str | None:
    host = urlsplit(url).netloc.lower()
    return next((name for suffix, name in PLATFORMS if host == suffix or host.endswith("." + suffix)), None)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(el: ET.Element, *names: str) -> str:
    for c in el:
        if _local(c.tag) in names and (c.text or "").strip():
            return c.text.strip()
    return ""


def parse_feed(xml_text: str) -> tuple[str, list[dict]]:
    """RSS 2.0 / Atom -> (feed title, entries[{title, link, published, summary}])."""
    root = ET.fromstring(xml_text)
    kind = _local(root.tag)
    if kind not in ("rss", "feed", "RDF"):
        raise ValueError(f"not a feed (root <{kind}>)")
    nodes = [e for e in root.iter() if _local(e.tag) in ("item", "entry")]
    entries = []
    for n in nodes:
        link = _child_text(n, "link")
        if not link:  # Atom: <link href="..."/>
            link = next((c.get("href", "") for c in n if _local(c.tag) == "link"), "")
        entries.append({"title": _child_text(n, "title"), "link": link,
                        "published": _child_text(n, "pubDate", "published", "updated", "date"),
                        "summary": _child_text(n, "description", "summary", "content", "encoded")})
    channel = next((c for c in root if _local(c.tag) == "channel"), root)
    return _child_text(channel, "title"), entries


class RssChangelogConnector:
    source_type = SourceType.RSS_CHANGELOG

    def __init__(self, http: httpx.Client, robots, delay):
        self.http, self.robots, self.delay = http, robots, delay

    def collect(self, competitor_id: int | str, target: str) -> RawDocument:
        m = _GH_RELEASES.match(target)
        url = f"{m.group(1)}/releases.atom" if m else target
        meta = {"platform": platform_of(url)}
        status, r, reason = polite_get(url, http=self.http, robots=self.robots, delay=self.delay)
        code = r.status_code if r is not None else 0
        if status != CollectionStatus.FETCHED:
            return make_doc(competitor_id, self.source_type, target, status, http_status=code,
                            metadata={**meta, "reason": reason})
        body = r.text
        try:
            title, entries = parse_feed(body)
        except (ET.ParseError, ValueError):
            entries = None  # not XML: treat as a changelog web page
        if entries is not None:
            md = "\n\n".join(f"## {e['title']}\n{e['published']}\n{e['summary']}".strip() for e in entries)
            return make_doc(competitor_id, self.source_type, target, CollectionStatus.FETCHED, raw=body, title=title,
                            markdown=md, http_status=code, metadata={**meta, "format": "feed", "entries": entries})
        try:
            title, md = html_to_markdown(body)
        except Exception as e:  # noqa: BLE001
            return make_doc(competitor_id, self.source_type, target, CollectionStatus.PARSE_ERROR, raw=body,
                            http_status=code, metadata={**meta, "reason": f"parse failed: {type(e).__name__}"})
        if not md:
            return make_doc(competitor_id, self.source_type, target, CollectionStatus.PARSE_ERROR, raw=body,
                            http_status=code, metadata={**meta, "reason": "no content after cleaning"})
        return make_doc(competitor_id, self.source_type, target, CollectionStatus.FETCHED, raw=body, title=title,
                        markdown=md, http_status=code, metadata={**meta, "format": "html"})
