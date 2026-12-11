"""Acquisition layer: discover monitorable pages from sitemap.xml + homepage navigation."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from .collector import RobotsPolicy
from .config import Settings
from .errors import Err, Ok, Result

KIND_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("pricing", re.compile(r"pric|plans?\b|billing", re.IGNORECASE)),
    ("features", re.compile(r"feature|product|platform|capabilit", re.IGNORECASE)),
    ("changelog", re.compile(r"changelog|release|what-?s-?new|updates", re.IGNORECASE)),
    ("blog", re.compile(r"\bblog|news|articles", re.IGNORECASE)),
    ("careers", re.compile(r"career|jobs|join-?us|hiring|work-with-us", re.IGNORECASE)),
]


@dataclass
class DiscoveredPage:
    url: str
    kind: str  # home | pricing | features | changelog | blog | careers
    source: str  # sitemap | nav | root


def normalize_url(url: str) -> str:
    p = urlsplit(url)
    path = p.path.rstrip("/") or "/"
    return urlunsplit((p.scheme, p.netloc.lower(), path, "", ""))


def classify(url: str, anchor_text: str = "") -> str | None:
    path = urlsplit(url).path
    if path in ("", "/"):
        return "home"
    for kind, pat in KIND_PATTERNS:
        if pat.search(path) or (anchor_text and pat.search(anchor_text)):
            return kind
    return None


def _sitemap_urls(client: httpx.Client, origin: str) -> list[str]:
    try:
        r = client.get(f"{origin}/sitemap.xml")
    except httpx.HTTPError:
        return []
    if r.status_code != 200:
        return []
    return re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text)


def discover(base_url: str, settings: Settings) -> Result[list[DiscoveredPage]]:
    parts = urlsplit(base_url if "://" in base_url else f"https://{base_url}")
    origin = f"{parts.scheme}://{parts.netloc}"
    host = parts.netloc.lower()
    robots = RobotsPolicy(settings.user_agent, min(settings.timeout, 15))
    candidates: list[tuple[str, str, str]] = [(origin + "/", "", "root")]
    with httpx.Client(timeout=settings.timeout, follow_redirects=True,
                      headers={"User-Agent": settings.user_agent}) as client:
        if robots.allowed(origin + "/sitemap.xml"):  # robots.txt first: nothing is fetched before it allows it
            candidates += [(u, "", "sitemap") for u in _sitemap_urls(client, origin)]
        if robots.allowed(origin + "/"):
            try:
                r = client.get(origin + "/")
                if r.status_code < 400:
                    soup = BeautifulSoup(r.text, "lxml")
                    for a in soup.find_all("a", href=True):
                        candidates.append((urljoin(origin + "/", a["href"]), a.get_text(" ", strip=True), "nav"))
            except httpx.HTTPError as e:
                if len(candidates) == 1:
                    return Err("discovery_failed", f"homepage unreachable: {e}")
    best: dict[str, DiscoveredPage] = {}
    for url, text, source in candidates:
        if urlsplit(url).netloc.lower() != host or urlsplit(url).scheme not in ("http", "https"):
            continue
        url = normalize_url(url)
        kind = classify(url, text)
        if not kind or not robots.allowed(url):
            continue
        cur = best.get(kind)
        # prefer the shortest path per kind (e.g. /pricing over /pricing/enterprise)
        if cur is None or len(urlsplit(url).path) < len(urlsplit(cur.url).path):
            best[kind] = DiscoveredPage(url=url, kind=kind, source=source)
    order = ["home", "pricing", "features", "changelog", "blog", "careers"]
    return Ok(sorted(best.values(), key=lambda d: order.index(d.kind)))
