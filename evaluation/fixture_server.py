"""Local fixture web server: one HTTP origin per fictional site, switchable BEFORE/AFTER versions.

Each site gets its own port (so robots.txt / sitemap.xml sit at the origin root like a real site).
`version` is server-wide; a page missing from after/ is served from before/ (unchanged page).
Special routes: 500 (failing page) and slow (sleeps longer than the collector timeout).
"""
from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from rivalwatch import netguard

FIXTURES = Path(__file__).parent / "fixtures"

SITES: dict[str, dict] = {
    "ledgerly": {
        "split": "tuning",
        "routes": {"/": "index.html", "/pricing": "pricing.html", "/features": "features.html",
                   "/changelog": "changelog.html", "/careers": "careers.html",
                   "/internal/roadmap": "internal/roadmap.html",
                   # Sprint 2 hard tuning pages (not linked from nav/sitemap; tracked as custom URLs)
                   "/compare": "compare.html", "/solutions/agencies": "agencies.html",
                   # Phase 2 collection cases: lazy-load + cookie banner + <details>, PDF, non-English
                   "/customers": "lazy.html", "/docs/price-sheet.pdf": "price-sheet.pdf", "/preise": "preise.html"},
        "fail": {"/status"},
        "slow": set(),
        "challenge": {"/members": "challenge.html"},  # 403 bot-challenge interstitial
    },
    "stackpulse": {
        "split": "heldout",
        "routes": {"/": "index.html", "/pricing": "pricing.html", "/product/features": "features.html",
                   "/changelog": "changelog.html", "/jobs": "careers.html",
                   "/internal/pricing-draft": "internal/pricing-draft.html"},
        "fail": {"/legal"},
        "slow": set(),
    },
    "quillbase": {
        "split": "heldout",
        "routes": {"/": "index.html", "/pricing": "pricing.html", "/features": "features.html",
                   "/releases": "changelog.html", "/careers": "careers.html"},
        "fail": set(),
        "slow": {"/status"},
    },
    # Blind held-out set (Sprint 2): frozen by blind/MANIFEST.sha256 before any Sprint 2 tuning.
    "tallyforge": {
        "split": "blind",
        "routes": {"/": "index.html", "/pricing": "pricing.html", "/platform": "platform.html",
                   "/updates": "updates.html", "/careers": "careers.html"},
        "fail": set(),
        "slow": set(),
    },
    "brightdock": {
        "split": "blind",
        "routes": {"/": "index.html", "/plans": "plans.html", "/features": "features.html",
                   "/changelog": "changelog.html", "/join-us": "careers.html"},
        "fail": {"/status"},
        "slow": set(),
    },
    # s4/p5 tuning pages: authored independently of blind2; all p5 prompt/validator iteration happens here.
    "corvane": {
        "split": "tuning_s4",
        "routes": {"/": "index.html", "/pricing": "pricing.html", "/uk/pricing": "uk-pricing.html"},
        "fail": set(),
        "slow": set(),
    },
    # Blind set 2 (s4/p5 pricing): frozen by blind2/MANIFEST.sha256 before any s4/p5 code.
    "fernloop": {
        "split": "blind2",
        "routes": {"/": "index.html", "/pricing": "pricing.html", "/eu/pricing": "eu-pricing.html"},
        "fail": set(),
        "slow": set(),
    },
    "quaymint": {
        "split": "blind2",
        "routes": {"/": "index.html", "/pricing": "pricing.html", "/in/pricing": "in-pricing.html"},
        "fail": set(),
        "slow": set(),
    },
}


class FixtureServer:
    def __init__(self, slow_seconds: float = 8.0, base_port: int = 0):
        self.version = "before"
        self.slow_seconds = slow_seconds
        self.base_port = base_port  # 0 = OS-assigned ports (tests/eval); fixed ports for the demo
        self.origins: dict[str, str] = {}
        self._servers: list[ThreadingHTTPServer] = []

    def _handler(self, site: str):
        server = self
        cfg = SITES[site]
        root = FIXTURES / cfg["split"] / site

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # keep test output quiet
                pass

            def _send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                    pass  # expected for the slow route: the collector timed out and closed the socket

            def do_GET(self):
                path = self.path.split("?")[0].rstrip("/") or "/"
                if path == "/robots.txt":
                    return self._send(200, (root / "robots.txt").read_bytes(), "text/plain")
                if path == "/sitemap.xml":
                    xml = (root / "sitemap.xml").read_text("utf-8").replace("{origin}", server.origins[site])
                    return self._send(200, xml.encode(), "application/xml")
                if path in cfg["fail"]:
                    return self._send(500, b"<h1>Internal Server Error</h1>")
                if path in cfg.get("challenge", {}):
                    return self._send(403, (root / "before" / cfg["challenge"][path]).read_bytes())
                if path in cfg["slow"]:
                    time.sleep(server.slow_seconds)
                    return self._send(200, b"<h1>Too late</h1>")
                rel = cfg["routes"].get(path)
                if rel is None:
                    return self._send(404, b"<h1>Not found</h1>")
                f = root / server.version / rel
                if not f.exists():
                    f = root / "before" / rel
                ctype = "application/pdf" if f.suffix == ".pdf" else "text/html; charset=utf-8"
                return self._send(200, f.read_bytes(), ctype)

        return H

    def __enter__(self) -> FixtureServer:
        for i, site in enumerate(SITES):
            port = self.base_port + i if self.base_port else 0
            httpd = ThreadingHTTPServer(("127.0.0.1", port), self._handler(site))
            self.origins[site] = f"http://127.0.0.1:{httpd.server_address[1]}"
            netguard.allow(self.origins[site])  # local fixture origins pass the SSRF guard in this process only
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            self._servers.append(httpd)
        return self

    def __exit__(self, *exc) -> None:
        for s in self._servers:
            s.shutdown()
            s.server_close()

    def url(self, site: str, path: str) -> str:
        return self.origins[site] + path
