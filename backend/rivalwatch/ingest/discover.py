"""discover_competitor_sources: find ingestable sources for a domain. Every probe is robots-gated and rate-limited;
a disallowed or failing probe is recorded in `report.skipped`, never worked around."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlsplit

import httpx

from .. import netguard
from ..collector import PoliteDelay, RobotsPolicy
from ..discovery import classify
from .connectors.ats import API
from .connectors.feed import _local
from .models import CollectionStatus, DiscoveredSource, DiscoveryReport, SourceType
from .net import polite_get

KINDS = ("pricing", "features", "security", "enterprise", "docs", "changelog")
FEED_PATHS = ("/feed", "/rss", "/blog/feed", "/feed.xml")
MAX_LINKED_FEEDS = 3  # <link rel="alternate"> feeds announced on the homepage (blog, press, changelog)
_ALT_FEED = re.compile(r"<link\b[^>]*\btype=[\"']application/(?:rss|atom)\+xml[\"'][^>]*>", re.IGNORECASE)
_HREF = re.compile(r"\bhref=[\"']([^\"']+)[\"']", re.IGNORECASE)
MAX_PER_KIND = 5
MAX_SUB_SITEMAPS = 3
_FEED_MARK = re.compile(r"<(rss|feed|rdf:RDF)\b", re.IGNORECASE)
DEFAULT_UA = "RivalWatchBot/0.1 (+academic research project; respects robots.txt)"


def _locs(xml_text: str) -> tuple[bool, list[str]]:
    root = ET.fromstring(xml_text)
    return _local(root.tag) == "sitemapindex", [e.text.strip() for e in root.iter() if _local(e.tag) == "loc" and e.text]


ASSET_EXT = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".avif", ".ico", ".css", ".js", ".json", ".xml", ".pdf",
             ".woff", ".woff2", ".ttf", ".mp4", ".webm", ".zip"}


def _is_page_url(url: str) -> bool:
    """A web page address: http(s) with a host, and not an image / script / font / download."""
    u = urlsplit(url)
    return u.scheme in ("http", "https") and bool(u.netloc) and not any(u.path.lower().endswith(e) for e in ASSET_EXT)


def _kind_of(url: str) -> str | None:
    if not _is_page_url(url):
        return None
    segs = [s.lower() for s in urlsplit(url).path.split("/") if s]
    hit = next((k for k in KINDS if k in segs or any(s.startswith(k) for s in segs[:1])), None)
    # top-level pages only for the synonym/multilingual map (/plans, /preise, /tarifs, /customers, /trust)
    return hit or (classify(url) if len(segs) == 1 else None)


def _slugs(domain: str) -> list[str]:
    labels = domain.lower().removeprefix("www.").split(".")
    base = labels[-2] if len(labels) >= 2 else labels[0]
    return list(dict.fromkeys([base, domain.lower().removeprefix("www.").replace(".", "")]))


def discover_competitor_sources(domain: str, *, http: httpx.Client | None = None, user_agent: str = DEFAULT_UA,
                                delay: float = 1.0, timeout: float = 10.0) -> DiscoveryReport:
    domain = domain.strip().lower().removeprefix("https://").removeprefix("http://").strip("/")
    own_client = http is None
    http = http or netguard.client(timeout=timeout)
    robots = RobotsPolicy(user_agent, timeout, client=http)
    pause = PoliteDelay(delay)
    origin = f"https://{domain}"
    report = DiscoveryReport(domain=domain, user_agent=user_agent, robots_status="unreachable")

    def get(url: str):
        status, r, reason = polite_get(url, http=http, robots=robots, delay=pause)
        if status != CollectionStatus.FETCHED:
            report.skipped.append(f"{url}: {reason}")
            return None
        return r

    def add(stype: SourceType, url: str, kind: str, evidence: str) -> None:
        if all(s.url != url for s in report.sources):
            report.sources.append(DiscoveredSource(source_type=stype, url=url, kind=kind, evidence=evidence))

    try:
        # robots.txt: policy for our UA and "*" is applied by RobotsPolicy (other bots' rules never matter)
        try:
            rr = http.get(f"{origin}/robots.txt", follow_redirects=True, headers={"User-Agent": user_agent})
            report.robots_status = "found" if rr.status_code < 400 else "missing" if rr.status_code < 500 else "unreachable"
        except httpx.HTTPError:
            report.robots_status = "unreachable"
        if report.robots_status == "unreachable":
            report.skipped.append(f"{origin}: robots.txt unreachable; no probes made")
            return report

        # sitemap(s)
        queue = [f"{origin}/sitemap.xml", *robots.site_maps(origin)]
        seen: set[str] = set()
        per_kind: dict[str, int] = {}
        subs = 0
        while queue:
            sm = queue.pop(0)
            if sm in seen:
                continue
            seen.add(sm)
            r = get(sm)
            if r is None:
                continue
            report.sitemaps_checked.append(sm)
            try:
                is_index, locs = _locs(r.text)
            except ET.ParseError:
                report.skipped.append(f"{sm}: not valid sitemap XML")
                continue
            for loc in locs:
                if is_index:
                    if subs < MAX_SUB_SITEMAPS:
                        subs += 1
                        queue.append(loc)
                    continue
                kind = _kind_of(loc)
                if kind and per_kind.get(kind, 0) < MAX_PER_KIND and urlsplit(loc).netloc.endswith(domain):
                    per_kind[kind] = per_kind.get(kind, 0) + 1
                    add(SourceType.SITEMAP_PAGE, loc, kind, f"listed in {sm}")

        # feeds: the ones the homepage announces first (blog / press / changelog), then common paths
        linked: list[str] = []
        home = get(origin + "/")
        if home is not None:
            for tag in _ALT_FEED.findall(home.text[:200_000]):
                m = _HREF.search(tag)
                url = urljoin(origin + "/", m.group(1)) if m else ""
                if url and urlsplit(url).netloc.endswith(domain) and url not in linked:
                    linked.append(url)
        for url in [*linked[:MAX_LINKED_FEEDS], *(origin + p for p in FEED_PATHS)]:
            if any(s.url == url for s in report.sources):
                continue
            r = get(url)
            if r is not None and _FEED_MARK.search(r.text[:2000]):
                how = "announced on the homepage" if url in linked else "200 with RSS/Atom markup"
                add(SourceType.RSS_CHANGELOG, url, "feed", how)

        # public ATS boards (slug guessed from the domain)
        for slug in _slugs(domain):
            for provider, tpl in API.items():
                url = tpl.format(t=slug)
                r = get(url)
                if r is None:
                    continue
                try:
                    data = r.json()
                except ValueError:
                    continue
                found = bool(data) if provider == "lever" else bool(data.get("content")) \
                    if provider == "smartrecruiters" and isinstance(data, dict) else isinstance(data, dict) and "jobs" in data
                if found:
                    add(SourceType.ATS_JOBS, url, provider, f"public {provider} board '{slug}' returned jobs payload")
    finally:
        if own_client:
            http.close()
    return report
