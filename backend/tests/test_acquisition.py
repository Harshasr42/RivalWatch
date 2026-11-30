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
