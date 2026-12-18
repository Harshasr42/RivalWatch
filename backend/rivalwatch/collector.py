"""Acquisition layer: polite, robots-aware page collection with Playwright (Chromium).

Sync API on purpose: runs execute in worker threads (API background thread / APScheduler),
which keeps Playwright's subprocess loop independent of the web server's event loop.
"""
from __future__ import annotations

import hashlib
import html as html_lib
import io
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
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from . import netguard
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


ALLOW, DISALLOW, UNREACHABLE = "allow", "disallow", "unreachable"

# Known consent-manager "accept"/"close" buttons only (OneTrust, Cookiebot, TrustArc, Didomi, Usercentrics, Osano,
# HubSpot, CookieYes, Quantcast, cookieconsent). We never click anything else on a page.
CONSENT_SELECTORS = (
    "#onetrust-accept-btn-handler", "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    "#CybotCookiebotDialogBodyButtonAccept", "#truste-consent-button", "#didomi-notice-agree-button",
    "[data-testid='uc-accept-all-button']", "button.osano-cm-accept-all", "#hs-eu-confirmation-button",
    ".cky-btn-accept", ".qc-cmp2-summary-buttons button[mode='primary']", ".cc-allow", ".cc-dismiss")
# Bot-challenge interstitials (Cloudflare, Akamai, PerimeterX, DataDome, Imperva). Detected, never bypassed.
CHALLENGE_MARKERS = ("cf-challenge", "challenges.cloudflare.com", "<title>just a moment...</title>",
                     "attention required! | cloudflare", "px-captcha", "captcha-delivery.com", "_incapsula_resource",
                     "access denied</title>")
BLOCKED_HINT = "the site blocks automated browsers - capture this page with the RivalWatch browser extension"
SCROLL_MAX_STEPS = 12  # lazy-load scroll cap (one viewport per step)

_SETTLE_JS = """async ([selectors, maxSteps]) => {
  for (const sel of selectors) {
    const el = document.querySelector(sel);
    if (el && el.offsetParent !== null) { el.click(); break; }
  }
  document.querySelectorAll('details:not([open])').forEach(d => { d.open = true; });
  let last = -1;
  for (let i = 0; i < maxSteps && document.body; i++) {
    const h = document.body.scrollHeight;
    if (h === last && window.scrollY + window.innerHeight >= h - 2) break;
    last = h;
    window.scrollBy(0, window.innerHeight);
    await new Promise(r => setTimeout(r, 250));
  }
  window.scrollTo(0, 0);
}"""


def is_pdf_url(url: str) -> bool:
    return urlsplit(url).path.lower().endswith(".pdf")


def pdf_to_html(data: bytes) -> str:
    """PDF text as minimal HTML (one <p> per non-empty line) so it goes through the same cleaner as a web page."""
    reader = PdfReader(io.BytesIO(data))
    lines = [ln.strip() for page in reader.pages for ln in (page.extract_text() or "").splitlines()]
    title = html_lib.escape(str((reader.metadata or {}).get("/Title") or ""))
    body = "".join(f"<p>{html_lib.escape(ln)}</p>" for ln in lines if ln)
    return f"<html><head><title>{title}</title></head><body><main>{body}</main></body></html>"


def is_challenge(status: int, html: str) -> bool:
    """A 403, or a bot-challenge interstitial. Markers count only on error pages (or the Cloudflare wait title),
    so a normal page that merely embeds a captcha widget is not misread as blocked."""
    low = html[:20000].lower()
    if status == 403 or "<title>just a moment...</title>" in low:
        return True
    return status >= 400 and any(m in low for m in CHALLENGE_MARKERS)


def _guard_route(route) -> None:
    """Playwright route handler: abort any request (navigation, redirect, subresource) to a non-public host.
    data:/blob: URLs never reach the network and pass."""
    url = route.request.url
    if url.startswith(("data:", "blob:")) or isinstance(netguard.check_url(url), Ok):
        route.continue_()
    else:
        route.abort("blockedbyclient")


class RobotsPolicy:
    """Caches robots.txt per origin. 4xx robots = allow all (RFC 9309); network/5xx = retried once, then the origin
    is "unreachable" - fetching is not allowed, but it is reported as unreachable, not as a robots block."""

    def __init__(self, user_agent: str, timeout: float, client: httpx.Client | None = None):
        self.user_agent = user_agent
        self.timeout = timeout
        self.client = client  # injectable (tests use httpx.MockTransport)
        self._cache: dict[str, RobotFileParser | None] = {}
        self._lock = threading.Lock()

    def _load(self, origin: str, attempts: int = 2) -> RobotFileParser | None:
        rp = RobotFileParser()
        for attempt in range(attempts):
            try:
                r = (self.client or netguard).get(f"{origin}/robots.txt", timeout=self.timeout, follow_redirects=True,
                                               headers={"User-Agent": self.user_agent})
            except httpx.HTTPError:
                r = None
            if r is not None and r.status_code < 500:
                break
            if attempt + 1 < attempts:
                time.sleep(1.0)
        else:
            return None  # unreachable after a retry -> do not fetch
        if 400 <= r.status_code < 500:
            rp.parse([])  # no robots.txt -> everything allowed
        else:
            rp.parse(r.text.splitlines())
        return rp

    def check(self, url: str) -> str:
        """ALLOW, DISALLOW or UNREACHABLE (robots.txt could not be read: nothing is fetched)."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        with self._lock:
            if origin not in self._cache:
                self._cache[origin] = self._load(origin)
            rp = self._cache[origin]
        if rp is None:
            return UNREACHABLE
        return ALLOW if rp.can_fetch(self.user_agent, url) else DISALLOW

    def allowed(self, url: str) -> bool:
        return self.check(url) == ALLOW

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
        guard = netguard.check_url(url)  # SSRF: before robots.txt, so nothing at all is sent to a private host
        if isinstance(guard, Err):
            return Err(PageStatus.COLLECTION_FAILURE, f"blocked: {guard.reason}")
        verdict = self.robots.check(url)
        if verdict == UNREACHABLE:
            return Err(PageStatus.COLLECTION_FAILURE, "robots.txt unreachable (retried) - not fetched; try again later")
        if verdict == DISALLOW:
            return Err(PageStatus.ROBOTS_BLOCKED, "disallowed by robots.txt")
        self.delay.wait(url)
        if is_pdf_url(url):
            return self._collect_pdf(url)
        timeout_ms = int(self.settings.timeout * 1000)
        start = time.monotonic()
        context = self._browser.new_context(user_agent=self.settings.user_agent,
                                            viewport={"width": 1366, "height": 900})
        try:
            context.route("**/*", _guard_route)  # every navigation, redirect hop and subresource
            page = context.new_page()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                # Let client-side rendering settle; pages that long-poll never go idle, so this is best-effort.
                page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 8000))
            except PlaywrightTimeout:
                pass
            page.wait_for_timeout(500)  # timers that render after idle (common in SPAs)
            status = resp.status if resp else 0
            final = netguard.check_url(page.url)
            if isinstance(final, Err):
                return Err(PageStatus.COLLECTION_FAILURE, f"blocked after redirect: {final.reason}")
            html = page.content() if status else ""
            if is_challenge(status, html):
                return Err(PageStatus.BLOCKED_BY_SITE, f"HTTP {status}: {BLOCKED_HINT}")
            if status >= 400 or status == 0:
                return Err(PageStatus.COLLECTION_FAILURE, f"HTTP {status}")
            self._settle(page)
            html = page.content()
            shot = self._screenshot(page, url) if self.screenshots else None
            return Ok(RawPage(url=url, final_url=page.url, html=html, http_status=status,
                              fetched_at=datetime.now(UTC),
                              elapsed_ms=int((time.monotonic() - start) * 1000), screenshot_path=shot))
        except PlaywrightTimeout:
            return Err(PageStatus.COLLECTION_FAILURE, f"timeout after {self.settings.timeout:.0f}s")
        except PlaywrightError as e:
            if "download is starting" in str(e).lower():  # a PDF served from a URL without .pdf
                return self._collect_pdf(url)
            return Err(PageStatus.COLLECTION_FAILURE, f"browser error: {str(e).splitlines()[0][:300]}")
        finally:
            context.close()

    def _settle(self, page) -> None:
        """Best-effort: accept a known cookie banner, open <details>, scroll (capped) so lazy content loads."""
        try:
            page.evaluate(_SETTLE_JS, [list(CONSENT_SELECTORS), SCROLL_MAX_STEPS])
            page.wait_for_timeout(400)
        except PlaywrightError:
            pass

    def _collect_pdf(self, url: str) -> Result[RawPage]:
        start = time.monotonic()
        try:
            r = netguard.get(url, timeout=self.settings.timeout, follow_redirects=True,
                          headers={"User-Agent": self.settings.user_agent})
        except httpx.TimeoutException:
            return Err(PageStatus.COLLECTION_FAILURE, f"timeout after {self.settings.timeout:.0f}s")
        except netguard.BlockedURL as e:
            return Err(PageStatus.COLLECTION_FAILURE, f"blocked: {e}")
        except httpx.HTTPError as e:
            return Err(PageStatus.COLLECTION_FAILURE, f"browser error: PDF fetch failed ({type(e).__name__})")
        if is_challenge(r.status_code, r.text if "html" in r.headers.get("content-type", "") else ""):
            return Err(PageStatus.BLOCKED_BY_SITE, f"HTTP {r.status_code}: {BLOCKED_HINT}")
        if r.status_code >= 400:
            return Err(PageStatus.COLLECTION_FAILURE, f"HTTP {r.status_code}")
        try:
            html = pdf_to_html(r.content)
        except (PdfReadError, ValueError, KeyError) as e:
            return Err(PageStatus.COLLECTION_FAILURE, f"unreadable PDF: {type(e).__name__}")
        return Ok(RawPage(url=url, final_url=str(r.url), html=html, http_status=r.status_code,
                          fetched_at=datetime.now(UTC), elapsed_ms=int((time.monotonic() - start) * 1000),
                          screenshot_path=None))

    def _screenshot(self, page, url: str) -> str | None:
        out_dir: Path = self.settings.screenshot_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        name = f"{hashlib.sha1(url.encode()).hexdigest()[:12]}_{int(time.time() * 1000)}.png"
        try:
            page.screenshot(path=str(out_dir / name), full_page=True, timeout=15000)
            return str(out_dir / name)
        except PlaywrightError:
            return None  # screenshot is optional; text collection already succeeded
