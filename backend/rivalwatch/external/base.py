"""Connector interface + a polite HTTP layer (clear user agent, per-host rate limit, on-disk cache with TTL,
backoff on 429/5xx). Every call returns Ok | Err; connectors never raise into the service."""
from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from ..config import Settings
from ..errors import Err, Ok, Result
from ..llm_client import DiskCache, RateLimiter


@dataclass
class CompanyCtx:
    id: int
    name: str
    domain: str | None  # official domain, e.g. "cal.com"
    aliases: list[str] = field(default_factory=list)
    context: list[str] = field(default_factory=list)  # industry / product keywords from the monitored profile


@dataclass
class RawItem:
    source: str
    kind: str  # news | social | repo | release | fact
    url: str
    title: str
    summary: str | None = None
    publisher: str | None = None
    publisher_url: str | None = None
    published_at: datetime | None = None
    native_id: str | None = None  # e.g. "hn:45098812", "wikidata:Q42"
    facts: dict = field(default_factory=dict)  # kind == fact: {key: value}
    entity_url: str | None = None  # official website the source claims for this entity (Wikidata P856, GitHub blog)
    raw: dict = field(default_factory=dict)


class Connector(Protocol):
    name: str
    requires: str | None  # setting/key needed, or None

    def available(self, settings: Settings) -> tuple[bool, str | None]: ...

    def fetch(self, company: CompanyCtx, http: Http) -> Result[list[RawItem]]: ...


RATES = {"api.gdeltproject.org": 10, "news.google.com": 10, "www.wikidata.org": 30, "en.wikipedia.org": 30,
         "api.github.com": 10, "hn.algolia.com": 30, "oauth.reddit.com": 30, "www.reddit.com": 10}


class Http:
    """GET/POST with cache (TTL), per-host rate limit and backoff. `key` names the request for mocks/logs."""

    def __init__(self, settings: Settings, cache_dir: Path | None = None, ttl_s: int = 6 * 3600,
                 transport: httpx.BaseTransport | None = None, max_attempts: int = 3):
        self.settings = settings
        self.cache = DiskCache((cache_dir or settings.cache_dir) / "external")
        self.ttl = ttl_s
        self.client = httpx.Client(timeout=min(settings.timeout, 20), follow_redirects=True, transport=transport,
                                   headers={"User-Agent": settings.user_agent})
        self.limiters: dict[str, RateLimiter] = {}
        self.max_attempts = max_attempts
        self.stats = {"requests": 0, "cache_hits": 0, "errors": 0}

    def _headers(self, url: str, headers: dict | None) -> dict | None:
        """Wikimedia policy: a descriptive User-Agent WITH contact info. The contact goes to *.wikidata.org /
        *.wikipedia.org only, never to any other service."""
        host = urlsplit(url).netloc
        if self.settings.contact_email and host.endswith(("wikidata.org", "wikipedia.org")):
            return {**(headers or {}), "User-Agent": f"{self.settings.user_agent.split(' (')[0]} "
                                                     f"(research project; contact: {self.settings.contact_email})"}
        return headers

    def _limit(self, url: str) -> None:
        host = urlsplit(url).netloc
        self.limiters.setdefault(host, RateLimiter(RATES.get(host, 20))).acquire()

    def get(self, url: str, key: str, params: dict | None = None, headers: dict | None = None,
            cache: bool = True) -> Result[str]:
        ck = DiskCache.key("http", url, json.dumps(params or {}, sort_keys=True))
        if cache and (hit := self.cache.get(ck)) is not None and time.time() - hit.get("t", 0) < self.ttl:
            self.stats["cache_hits"] += 1
            return Ok(hit["v"])
        for attempt in range(self.max_attempts):
            self._limit(url)
            self.stats["requests"] += 1
            try:
                r = self.client.get(url, params=params, headers=self._headers(url, headers))
            except httpx.HTTPError as e:
                if attempt == self.max_attempts - 1:
                    self.stats["errors"] += 1
                    return Err("unavailable", f"{key}: {type(e).__name__}")
                time.sleep(1.5 * 2 ** attempt + random.random())
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < self.max_attempts - 1:
                wait = float(r.headers.get("retry-after") or 0) or 2.0 * 2 ** attempt
                time.sleep(min(wait, 30) + random.random())
                continue
            if r.status_code >= 400:
                self.stats["errors"] += 1
                return Err("error", f"{key}: HTTP {r.status_code}")
            if cache:
                self.cache.put(ck, {"t": time.time(), "v": r.text})
            return Ok(r.text)
        return Err("unavailable", f"{key}: exhausted retries")

    def post(self, url: str, key: str, data: dict, auth: tuple[str, str] | None = None) -> Result[str]:
        self._limit(url)
        self.stats["requests"] += 1
        try:
            r = self.client.post(url, data=data, auth=auth)
        except httpx.HTTPError as e:
            return Err("unavailable", f"{key}: {type(e).__name__}")
        return Ok(r.text) if r.status_code < 400 else Err("error", f"{key}: HTTP {r.status_code}")


class MockHttp(Http):
    """Offline responses from files: <dir>/<key>.json|.xml (evaluation fixtures, demo workspace, tests)."""

    def __init__(self, root: Path, settings: Settings | None = None):  # no network client, no cache
        self.root = root
        self.settings = settings
        self.stats = {"requests": 0, "cache_hits": 0, "errors": 0}

    def get(self, url: str, key: str, params: dict | None = None, headers: dict | None = None,
            cache: bool = True) -> Result[str]:
        self.stats["requests"] += 1
        for ext in (".json", ".xml"):
            p = self.root / f"{key}{ext}"
            if p.exists():
                return Ok(p.read_text("utf-8"))
        return Err("unavailable", f"{key}: no recorded response")

    def post(self, url: str, key: str, data: dict, auth=None) -> Result[str]:
        return self.get(url, key)
