"""Acquisition layer: polite, robots-aware page collection with Playwright (Chromium).

Sync API on purpose: runs execute in worker threads (API background thread / APScheduler),
which keeps Playwright's subprocess loop independent of the web server's event loop.
"""
from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

from .config import Settings
from .errors import Err, Ok, PageStatus, Result


@dataclass
class RawPage:
    url: str
    final_url: str
    html: str
    http_status: int
    fetched_at: datetime
    elapsed_ms: int
    screenshot_path: str | None


class RobotsPolicy:
    """Caches robots.txt per origin. 4xx robots = allow all; network/5xx = disallow (conservative)."""

    def __init__(self, user_agent: str, timeout: float, client: httpx.Client | None = None):
        self.user_agent = user_agent
        self.timeout = timeout
        self.client = client  # injectable (tests use httpx.MockTransport)
        self._cache: dict[str, RobotFileParser | None] = {}
        self._lock = threading.Lock()

    def _load(self, origin: str) -> RobotFileParser | None:
        rp = RobotFileParser()
        try:
            r = (self.client or httpx).get(f"{origin}/robots.txt", timeout=self.timeout, follow_redirects=True,
                                           headers={"User-Agent": self.user_agent})
        except httpx.HTTPError:
            return None  # unknown -> disallow
        if 400 <= r.status_code < 500:
            rp.parse([])  # no robots.txt -> everything allowed
        elif r.status_code >= 500:
            return None
        else:
            rp.parse(r.text.splitlines())
        return rp

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        with self._lock:
            if origin not in self._cache:
                self._cache[origin] = self._load(origin)
            rp = self._cache[origin]
        return rp is not None and rp.can_fetch(self.user_agent, url)

    def site_maps(self, origin: str) -> list[str]:
        """`Sitemap:` lines from robots.txt (empty if robots is missing/unreachable)."""
        with self._lock:
            if origin not in self._cache:
                self._cache[origin] = self._load(origin)
            rp = self._cache[origin]
        return list(rp.site_maps() or []) if rp else []


class PoliteDelay:
    """Minimum gap between requests to the same host."""

    def __init__(self, delay: float):
        self.delay = delay
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, url: str) -> None:
        host = urlsplit(url).netloc
        with self._lock:
            now = time.monotonic()
            due = self._last.get(host, 0.0) + self.delay
            sleep_for = max(0.0, due - now)
            self._last[host] = now + sleep_for
        if sleep_for:
            time.sleep(sleep_for)


class Collector:
    """Use as a context manager: `with Collector(settings) as c: c.collect(url)`."""

    def __init__(self, settings: Settings, screenshots: bool = True):
        self.settings = settings
        self.screenshots = screenshots
        self.robots = RobotsPolicy(settings.user_agent, min(settings.timeout, 15))
        self.delay = PoliteDelay(settings.request_delay)
        self._pw = None
        self._browser = None

    def __enter__(self) -> Collector:
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True, args=[
            "--disable-dev-shm-usage", "--disable-gpu", "--no-zygote", "--renderer-process-limit=1", "--disable-extensions"])
        return self

    def __exit__(self, *exc) -> None:
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()

    def collect(self, url: str) -> Result[RawPage]:
        if urlsplit(url).scheme not in ("http", "https"):
            return Err(PageStatus.COLLECTION_FAILURE, f"unsupported URL scheme: {url}")
        if not self.robots.allowed(url):
            return Err(PageStatus.ROBOTS_BLOCKED, "disallowed by robots.txt (or robots.txt unreachable)")
        self.delay.wait(url)
        timeout_ms = int(self.settings.timeout * 1000)
        start = time.monotonic()
        context = self._browser.new_context(user_agent=self.settings.user_agent,
                                            viewport={"width": 1366, "height": 900})
        try:
            page = context.new_page()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                # Let client-side rendering settle; pages that long-poll never go idle, so this is best-effort.
                page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 8000))
            except PlaywrightTimeout:
                pass
            page.wait_for_timeout(500)  # timers that render after idle (common in SPAs)
            status = resp.status if resp else 0
            if status >= 400 or status == 0:
                return Err(PageStatus.COLLECTION_FAILURE, f"HTTP {status}")
            html = page.content()
            shot = self._screenshot(page, url) if self.screenshots else None
            return Ok(RawPage(url=url, final_url=page.url, html=html, http_status=status,
                              fetched_at=datetime.now(UTC),
                              elapsed_ms=int((time.monotonic() - start) * 1000), screenshot_path=shot))
        except PlaywrightTimeout:
            return Err(PageStatus.COLLECTION_FAILURE, f"timeout after {self.settings.timeout:.0f}s")
        except PlaywrightError as e:
            return Err(PageStatus.COLLECTION_FAILURE, f"browser error: {str(e).splitlines()[0][:300]}")
        finally:
            context.close()

    def _screenshot(self, page, url: str) -> str | None:
        out_dir: Path = self.settings.screenshot_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        name = f"{hashlib.sha1(url.encode()).hexdigest()[:12]}_{int(time.time() * 1000)}.png"
        try:
            page.screenshot(path=str(out_dir / name), full_page=True, timeout=15000)
            return str(out_dir / name)
        except PlaywrightError:
            return None  # screenshot is optional; text collection already succeeded
