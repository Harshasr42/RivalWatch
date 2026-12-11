"""Collector + discovery against the local fixture server (real Chromium)."""
from rivalwatch.collector import Collector
from rivalwatch.discovery import classify, discover
from rivalwatch.errors import Err, Ok, PageStatus


def test_classify():
    assert classify("https://x.com/") == "home"
    assert classify("https://x.com/plans") == "pricing"
    assert classify("https://x.com/jobs") == "careers"
    assert classify("https://x.com/whats-new") == "changelog"
    assert classify("https://x.com/about") is None
    assert classify("https://x.de/preise") == "pricing" and classify("https://x.fr/tarifs") == "pricing"
    assert classify("https://x.es/precios") == "pricing" and classify("https://x.com/product/integrations") == "integrations"
    assert classify("https://x.com/case-studies") == "customers" and classify("https://x.com/trust") == "security"
    assert classify("https://x.com/newsroom") == "blog" and classify("https://x.de/karriere") == "careers"
    assert classify("https://x.com/p/42", "Erfolgsgeschichten") is None  # left for the LLM fallback


def test_discover_llm_fallback_labels_unknown_nav_links(monkeypatch, settings):
    import json

    import httpx

    from rivalwatch import discovery as disc
    from rivalwatch.llm_client import FakeLLM

    home = '<a href="/p/42">Erfolgsgeschichten</a><a href="/preise">Preise</a><a href="/impressum">Impressum</a>'

    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text=home) if req.url.path == "/" else httpx.Response(404)

    real = httpx.Client
    monkeypatch.setattr(disc.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(disc.RobotsPolicy, "allowed", lambda self, url: True)
    prompts = []

    def responder(prompt):
        prompts.append(prompt)
        idx = next(ln.split(".")[0] for ln in prompt.splitlines() if "Erfolgsgeschichten" in ln)
        return json.dumps({"links": [{"i": int(idx), "kind": "customers"}]})

    res = disc.discover("https://acme.de", settings, FakeLLM(responder))
    got = {d.kind: (d.url.removeprefix("https://acme.de"), d.source) for d in res.value}
    assert got["pricing"] == ("/preise", "nav") and got["customers"] == ("/p/42", "nav-llm")
    assert len(prompts) == 1 and "Preise" not in prompts[0]  # keyword hits never go to the model


def test_discover_finds_pages_via_sitemap_and_nav_respecting_robots(server, settings):
    res = discover(server.origins["stackpulse"], settings)
    assert isinstance(res, Ok)
    kinds = {d.kind: d.url.removeprefix(server.origins["stackpulse"]) for d in res.value}
    assert kinds == {"home": "/", "pricing": "/pricing", "features": "/product/features",
                     "changelog": "/changelog", "careers": "/jobs"}


def test_collector_statuses(server, settings):
    server.version = "before"
    with Collector(settings, screenshots=True) as c:
        ok = c.collect(server.url("ledgerly", "/pricing"))
        js = c.collect(server.url("ledgerly", "/features"))
        blocked = c.collect(server.url("ledgerly", "/internal/roadmap"))
        failing = c.collect(server.url("ledgerly", "/status"))
        slow = c.collect(server.url("quillbase", "/status"))
    assert isinstance(ok, Ok) and "$29 / month" in ok.value.html and ok.value.screenshot_path
    assert isinstance(js, Ok) and "Multi-currency ledgers" in js.value.html  # rendered by JS
    assert isinstance(blocked, Err) and blocked.kind == PageStatus.ROBOTS_BLOCKED
    assert isinstance(failing, Err) and failing.kind == PageStatus.COLLECTION_FAILURE and "500" in failing.reason
    assert isinstance(slow, Err) and slow.kind == PageStatus.COLLECTION_FAILURE and "timeout" in slow.reason


def test_collector_rejects_non_http(settings):
    with Collector(settings, screenshots=False) as c:
        r = c.collect("file:///etc/passwd")
    assert isinstance(r, Err)


def test_collector_real_world_pages(server, settings):
    """Lazy-load scroll, cookie banner, <details>, PDF text, non-English page, bot challenge (Phase 2)."""
    server.version = "before"
    with Collector(settings, screenshots=False) as c:
        lazy = c.collect(server.url("ledgerly", "/customers"))
        pdf = c.collect(server.url("ledgerly", "/docs/price-sheet.pdf"))
        de = c.collect(server.url("ledgerly", "/preise"))
        wall = c.collect(server.url("ledgerly", "/members"))
    assert isinstance(lazy, Ok) and "Northwind Traders" in lazy.value.html  # only rendered after scrolling
    assert 'data-consent="accepted"' in lazy.value.html and "<details open" in lazy.value.html
    assert isinstance(pdf, Ok) and "Growth: $79 / month" in pdf.value.html
    assert isinstance(de, Ok) and "79 € pro Monat" in de.value.html
    assert isinstance(wall, Err) and wall.kind == PageStatus.BLOCKED_BY_SITE and "browser extension" in wall.reason


def test_robots_4xx_allows_unreachable_is_not_a_block(monkeypatch):
    import httpx

    from rivalwatch import collector as col

    monkeypatch.setattr(col.time, "sleep", lambda _s: None)
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if req.url.host == "gone.test":
            return httpx.Response(404)
        raise httpx.ConnectError("down")

    rp = col.RobotsPolicy("RivalWatch", 1, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert rp.check("https://gone.test/pricing") == col.ALLOW
    assert rp.check("https://down.test/pricing") == col.UNREACHABLE
    assert calls.count("down.test") == 2  # retried once, then cached for the run
    rp.check("https://down.test/other")
    assert calls.count("down.test") == 2


def test_is_challenge_ignores_captcha_widgets_on_normal_pages():
    from rivalwatch.collector import is_challenge

    assert is_challenge(403, "")
    assert is_challenge(503, '<script src="https://challenges.cloudflare.com/x.js">')
    assert not is_challenge(200, '<form><script src="https://challenges.cloudflare.com/turnstile.js">')
