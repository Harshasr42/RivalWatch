"""Multi-lane ingestion + discovery. All network is httpx.MockTransport; no browser, no LLM, no blind fixtures."""
from __future__ import annotations

import httpx
import pytest

from rivalwatch.collector import PoliteDelay, RobotsPolicy
from rivalwatch.ingest import (
    AtsJobsConnector,
    CollectionStatus,
    RssChangelogConnector,
    SourceType,
    UserSnapshotConnector,
    WebPageConnector,
    default_registry,
    discover_competitor_sources,
)
from rivalwatch.ingest.connectors.ats import seniority
from rivalwatch.ingest.connectors.web import Fetched, FetchTimeout

UA = "RivalWatchBot/0.1 (+test)"

ROBOTS_OK = "User-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nDisallow: /private\n"
ROBOTS_BLOCK_US = "User-agent: RivalWatchBot\nDisallow: /\n"
ROBOTS_BLOCK_STAR = "User-agent: *\nDisallow: /\n"

HTML = """<html><head><title>Acme Pricing</title></head><body>
<nav><a href="/">Home</a><a href="/pricing">Pricing</a></nav>
<div class="cookie-banner">We use cookies</div>
<main><h1>Pricing</h1><p>Simple plans.</p>
<table><tr><th>Plan</th><th>Price</th></tr><tr><td>Pro</td><td>$49/mo</td></tr></table>
<ul><li>SSO</li></ul></main>
<footer>(c) Acme legal links</footer></body></html>"""

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>Acme Changelog</title>
<item><title>v2.0</title><link>https://acme.com/c/2</link><pubDate>Mon, 01 Jan 2026</pubDate>
<description>New SSO</description></item></channel></rss>"""
ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>acme/app releases</title>
<entry><title>1.4.0</title><link href="https://github.com/acme/app/releases/tag/1.4.0"/>
<updated>2026-02-01T00:00:00Z</updated><content>Audit logs</content></entry></feed>"""

GREENHOUSE = {"jobs": [
    {"title": "Senior Backend Engineer", "location": {"name": "Remote"}, "departments": [{"name": "Engineering"}],
     "absolute_url": "https://boards.greenhouse.io/acme/jobs/1"},
    {"title": "VP of Sales", "location": {"name": "NYC"}, "departments": [], "absolute_url": "u2"}]}
LEVER = [{"text": "Staff Data Scientist", "categories": {"department": "Data", "location": "Berlin"}, "hostedUrl": "u"}]
ASHBY = {"jobs": [{"title": "Product Design Intern", "department": "Design", "location": "SF", "jobUrl": "u"}]}

SITEMAP = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://acme.com/pricing</loc></url><url><loc>https://acme.com/docs/start</loc></url>
<url><loc>https://acme.com/blog/hello</loc></url><url><loc>https://other.com/security</loc></url></urlset>"""


def client(routes: dict[str, httpx.Response | Exception]) -> httpx.Client:
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        seen.append(url)
        hit = routes.get(url)
        if isinstance(hit, Exception):
            raise hit
        return hit if hit is not None else httpx.Response(404)

    c = httpx.Client(transport=httpx.MockTransport(handler))
    c.seen = seen  # type: ignore[attr-defined]
    return c


def r(text: str = "", status: int = 200, json=None) -> httpx.Response:
    return httpx.Response(status, json=json) if json is not None else httpx.Response(status, text=text)


def parts(routes):
    http = client(routes)
    return http, RobotsPolicy(UA, 5, client=http), PoliteDelay(0)


# ---- WebPageConnector -------------------------------------------------------------------------------------------

def web(routes, fetch):
    http, robots, delay = parts(routes)
    return WebPageConnector(fetch, robots, delay)


def test_web_cleans_boilerplate_keeps_tables_and_headings():
    doc = web({"https://acme.com/robots.txt": r(ROBOTS_OK)}, lambda u: Fetched(200, HTML)).collect(1, "https://acme.com/pricing")
    assert doc.status == CollectionStatus.FETCHED and doc.source_type == SourceType.WEB_PAGE
    assert doc.canonical_title == "Acme Pricing" and doc.http_status == 200 and doc.raw_html_hash
    md = doc.clean_markdown
    assert "# Pricing" in md and "| Pro | $49/mo |" in md and "- SSO" in md
    assert "legal links" not in md and "cookies" not in md and "Home" not in md


def test_web_robots_disallowed_never_fetches():
    called = []
    doc = web({"https://acme.com/robots.txt": r(ROBOTS_BLOCK_US)},
              lambda u: called.append(u) or Fetched(200, HTML)).collect(1, "https://acme.com/pricing")
    assert doc.status == CollectionStatus.ROBOTS_DISALLOWED and not called and doc.clean_markdown == ""


def test_web_only_our_agent_and_star_rules_apply():
    # GPTBot is disallowed everywhere in ROBOTS_OK, but that must not block us
    c = web({"https://acme.com/robots.txt": r(ROBOTS_OK)}, lambda u: Fetched(200, HTML))
    assert c.collect(1, "https://acme.com/pricing").status == CollectionStatus.FETCHED
    assert c.collect(1, "https://acme.com/private/x").status == CollectionStatus.ROBOTS_DISALLOWED  # "*" rule applies
    assert web({"https://acme.com/robots.txt": r(ROBOTS_BLOCK_STAR)}, lambda u: Fetched(200, HTML)).collect(
        1, "https://acme.com/").status == CollectionStatus.ROBOTS_DISALLOWED


@pytest.mark.parametrize("code", [403, 429, 503])
def test_web_http_blocked(code):
    doc = web({"https://acme.com/robots.txt": r(ROBOTS_OK)}, lambda u: Fetched(code, "")).collect(1, "https://acme.com/")
    assert doc.status == CollectionStatus.HTTP_BLOCKED and doc.http_status == code


def test_web_timeout_and_fetcher_crash_do_not_raise():
    def boom(u):
        raise RuntimeError("x")

    def slow(u):
        raise FetchTimeout("timeout after 30s")
    routes = {"https://acme.com/robots.txt": r(ROBOTS_OK)}
    assert web(routes, slow).collect(1, "https://acme.com/").status == CollectionStatus.TIMEOUT
    assert web(routes, boom).collect(1, "https://acme.com/").status == CollectionStatus.PARSE_ERROR


def test_web_empty_page_is_parse_error():
    doc = web({"https://acme.com/robots.txt": r(ROBOTS_OK)},
              lambda u: Fetched(200, "<html><body><nav>x</nav></body></html>")).collect(1, "https://acme.com/")
    assert doc.status == CollectionStatus.PARSE_ERROR


def test_doc_id_is_deterministic_and_content_sensitive():
    c = web({"https://acme.com/robots.txt": r(ROBOTS_OK)}, lambda u: Fetched(200, HTML))
    a, b = c.collect(1, "https://acme.com/p"), c.collect(1, "https://acme.com/p")
    assert a.id == b.id
    c2 = web({"https://acme.com/robots.txt": r(ROBOTS_OK)}, lambda u: Fetched(200, HTML + "<!--x--><p>new</p>"))
    assert c2.collect(1, "https://acme.com/p").id != a.id


# ---- RssChangelogConnector --------------------------------------------------------------------------------------

def feed(routes):
    http, robots, delay = parts(routes)
    return RssChangelogConnector(http, robots, delay)


def test_rss_feed_parsed():
    doc = feed({"https://acme.com/robots.txt": r(ROBOTS_OK), "https://acme.com/rss": r(RSS)}).collect(1, "https://acme.com/rss")
    assert doc.status == CollectionStatus.FETCHED and doc.canonical_title == "Acme Changelog"
    assert doc.metadata["entries"][0]["title"] == "v2.0" and "New SSO" in doc.clean_markdown


def test_github_releases_url_uses_atom():
    routes = {"https://github.com/robots.txt": r("User-agent: *\nAllow: /\n"),
              "https://github.com/acme/app/releases.atom": r(ATOM)}
    doc = feed(routes).collect(1, "https://github.com/acme/app/releases")
    assert doc.status == CollectionStatus.FETCHED and doc.metadata["platform"] == "github"
    assert doc.metadata["entries"][0]["link"].endswith("1.4.0") and "Audit logs" in doc.clean_markdown


def test_changelog_html_page_falls_back_to_cleaner():
    routes = {"https://acme.headwayapp.co/robots.txt": r(""), "https://acme.headwayapp.co/": r(HTML)}
    doc = feed(routes).collect(1, "https://acme.headwayapp.co/")
    assert doc.status == CollectionStatus.FETCHED and doc.metadata["platform"] == "headway" and "# Pricing" in doc.clean_markdown


def test_feed_robots_and_blocked():
    assert feed({"https://acme.com/robots.txt": r(ROBOTS_BLOCK_US)}).collect(
        1, "https://acme.com/rss").status == CollectionStatus.ROBOTS_DISALLOWED
    assert feed({"https://acme.com/robots.txt": r(ROBOTS_OK), "https://acme.com/rss": r("", 403)}).collect(
        1, "https://acme.com/rss").status == CollectionStatus.HTTP_BLOCKED
    assert feed({"https://acme.com/robots.txt": r(ROBOTS_OK), "https://acme.com/rss": httpx.ReadTimeout("t")}).collect(
        1, "https://acme.com/rss").status == CollectionStatus.TIMEOUT


# ---- AtsJobsConnector -------------------------------------------------------------------------------------------

def ats(routes):
    http, robots, delay = parts(routes)
    return AtsJobsConnector(http, robots, delay)


@pytest.mark.parametrize("target,url,payload,n", [
    ("greenhouse:acme", "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true", GREENHOUSE, 2),
    ("https://jobs.lever.co/acme", "https://api.lever.co/v0/postings/acme?mode=json", LEVER, 1),
    ("ashby:acme", "https://api.ashbyhq.com/posting-api/job-board/acme", ASHBY, 1),
])
def test_ats_providers_normalised(target, url, payload, n):
    host = url.split("/")[2]
    doc = ats({f"https://{host}/robots.txt": r("", 404), url: r(json=payload)}).collect(1, target)
    assert doc.status == CollectionStatus.FETCHED and doc.source_type == SourceType.ATS_JOBS
    assert doc.metadata["role_count"] == n
    role = doc.metadata["roles"][0]
    assert set(role) >= {"title", "department", "seniority", "location"}


def test_ats_fields_and_seniority():
    url = "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"
    doc = ats({"https://boards-api.greenhouse.io/robots.txt": r("", 404), url: r(json=GREENHOUSE)}).collect(1, "greenhouse:acme")
    eng, vp = doc.metadata["roles"]
    assert (eng["department"], eng["seniority"], eng["location"]) == ("Engineering", "senior", "Remote")
    assert vp["seniority"] == "exec" and vp["department"] == ""
    assert [seniority(t) for t in ("Staff Data Scientist", "Design Intern", "Account Executive", "Head of Growth")] == [
        "staff", "intern", "mid", "director"]


def test_ats_bad_target_bad_payload_and_404():
    assert ats({}).collect(1, "workday:acme").status == CollectionStatus.PARSE_ERROR
    assert ats({}).collect(1, "greenhouse:a/../b").status == CollectionStatus.PARSE_ERROR
    url = "https://api.lever.co/v0/postings/acme?mode=json"
    assert ats({"https://api.lever.co/robots.txt": r("", 404), url: r(json={"oops": 1})}).collect(
        1, "lever:acme").status == CollectionStatus.PARSE_ERROR
    assert ats({"https://api.lever.co/robots.txt": r("", 404)}).collect(1, "lever:acme").status == CollectionStatus.HTTP_BLOCKED


# ---- UserSnapshotConnector --------------------------------------------------------------------------------------

def test_snapshot_html_uses_same_cleaner_as_web():
    doc = UserSnapshotConnector().collect(7, HTML)
    assert doc.status == CollectionStatus.FETCHED and doc.source_type == SourceType.USER_SNAPSHOT
    assert "| Pro | $49/mo |" in doc.clean_markdown and "legal links" not in doc.clean_markdown
    assert doc.http_status == 0 and doc.metadata["provenance"] == "user_supplied"


def test_snapshot_text_and_empty():
    c = UserSnapshotConnector()
    assert c.collect(7, "Pro plan\n\n  $49 per seat ").clean_markdown == "Pro plan\n\n$49 per seat"
    assert c.collect(7, "   ").status == CollectionStatus.PARSE_ERROR


def test_registry_dispatch():
    http, robots, delay = parts({"https://acme.com/robots.txt": r(ROBOTS_OK)})
    reg = default_registry(lambda u: Fetched(200, HTML), http, robots, delay)
    assert reg.collect(1, SourceType.WEB_PAGE, "https://acme.com/").status == CollectionStatus.FETCHED
    assert reg.collect(1, SourceType.USER_SNAPSHOT, "plain text").status == CollectionStatus.FETCHED
    assert reg.get(SourceType.SITEMAP_PAGE).source_type == SourceType.SITEMAP_PAGE


# ---- discover_competitor_sources --------------------------------------------------------------------------------

def test_discovery_finds_sitemap_feed_and_ats():
    routes = {
        "https://acme.com/robots.txt": r(ROBOTS_OK + "\nSitemap: https://acme.com/sitemap.xml\n"),
        "https://acme.com/sitemap.xml": r(SITEMAP),
        "https://acme.com/feed": r(RSS), "https://acme.com/rss": r("<html>spa catch-all</html>"),
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true": r(json=GREENHOUSE),
        "https://api.lever.co/v0/postings/acme?mode=json": r(json=[]),  # empty board -> not a hit
        "https://api.ashbyhq.com/posting-api/job-board/acme": r(json=ASHBY),
    }
    http = client(routes)
    rep = discover_competitor_sources("acme.com", http=http, user_agent=UA, delay=0)
    found = {(s.source_type, s.kind, s.url) for s in rep.sources}
    assert (SourceType.SITEMAP_PAGE, "pricing", "https://acme.com/pricing") in found
    assert (SourceType.SITEMAP_PAGE, "docs", "https://acme.com/docs/start") in found
    assert not any("blog" in u or "other.com" in u for _, _, u in found)
    assert (SourceType.RSS_CHANGELOG, "feed", "https://acme.com/feed") in found
    assert not any(u.endswith("/rss") for _, _, u in found)
    assert {k for t, k, _ in found if t == SourceType.ATS_JOBS} == {"greenhouse", "ashby"}
    assert rep.robots_status == "found" and rep.sitemaps_checked == ["https://acme.com/sitemap.xml"]


def test_discovery_follows_sitemap_index_once():
    index = '<sitemapindex xmlns="x"><sitemap><loc>https://acme.com/s1.xml</loc></sitemap></sitemapindex>'
    routes = {"https://acme.com/robots.txt": r("", 404), "https://acme.com/sitemap.xml": r(index),
              "https://acme.com/s1.xml": r(SITEMAP)}
    rep = discover_competitor_sources("acme.com", http=client(routes), user_agent=UA, delay=0)
    assert any(s.kind == "pricing" for s in rep.sources) and rep.robots_status == "missing"


def test_discovery_respects_robots_makes_no_probes():
    http = client({"https://acme.com/robots.txt": r(ROBOTS_BLOCK_US)})
    rep = discover_competitor_sources("acme.com", http=http, user_agent=UA, delay=0)
    assert rep.sources == [] and rep.skipped
    assert all("robots.txt" in u for u in http.seen if "acme.com" in u)  # type: ignore[attr-defined]
    # third-party ATS hosts are governed by their own robots.txt, not the competitor's


def test_discovery_robots_unreachable_means_no_probes():
    http = client({"https://acme.com/robots.txt": httpx.ConnectError("down")})
    rep = discover_competitor_sources("https://acme.com/", http=http, user_agent=UA, delay=0)
    assert rep.domain == "acme.com" and rep.robots_status == "unreachable" and rep.sources == []


def test_discovery_follows_homepage_feed_links_and_new_ats():
    home = ('<html><head><link rel="alternate" type="application/rss+xml" href="/blog/index.xml">'
            '<link rel="alternate" type="application/atom+xml" href="https://evil.example/feed"></head></html>')
    routes = {"https://acme.com/robots.txt": r("", 404), "https://acme.com/": r(home),
              "https://acme.com/blog/index.xml": r(RSS),
              "https://apply.workable.com/api/v1/widget/accounts/acme": r(json={"name": "Acme", "jobs": [
                  {"title": "Senior Engineer", "department": "R&D", "city": "Berlin", "country": "Germany",
                   "url": "https://apply.workable.com/acme/j/1"}]}),
              "https://api.smartrecruiters.com/v1/companies/acme/postings": r(json={"totalFound": 0, "content": []})}
    rep = discover_competitor_sources("acme.com", http=client(routes), user_agent=UA, delay=0)
    found = {(s.source_type, s.kind, s.url) for s in rep.sources}
    assert (SourceType.RSS_CHANGELOG, "feed", "https://acme.com/blog/index.xml") in found
    assert not any("evil" in u for _, _, u in found)  # feeds off the competitor's domain are ignored
    assert {k for t, k, _ in found if t == SourceType.ATS_JOBS} == {"workable"}  # empty SmartRecruiters = no hit


def test_ats_workable_and_smartrecruiters_normalise():
    sr = {"content": [{"id": "7", "name": "Head of Sales", "company": {"identifier": "acme"},
                       "department": {"label": "Sales"}, "location": {"city": "Austin", "country": "us"}}]}
    routes = {"https://api.smartrecruiters.com/v1/companies/acme/postings": r(json=sr)}
    http, robots, delay = parts(routes)
    doc = AtsJobsConnector(http, robots, delay).collect(1, "https://jobs.smartrecruiters.com/acme")
    assert doc.status == CollectionStatus.FETCHED
    role = doc.metadata["roles"][0]
    assert (role["title"], role["department"], role["seniority"], role["location"]) == \
        ("Head of Sales", "Sales", "director", "Austin, us")
    from rivalwatch.ingest.connectors.ats import parse_target
    assert parse_target("https://apply.workable.com/api/v1/widget/accounts/acme") == ("workable", "acme")
    assert parse_target("https://apply.workable.com/acme/") == ("workable", "acme")


def test_clean_keeps_split_price_in_div_and_span():
    from rivalwatch.ingest.clean import html_to_markdown

    card = ("<body><div class='card'><h2>Starter</h2><div><span>$</span><span>15</span><span>/month</span></div>"
            "<div><strong>Per seat</strong>, billed annually</div><p>Starter features</p></div></body>")
    _, md = html_to_markdown(card)
    assert "$15/month" in md and "Per seat, billed annually" in md
    assert md.index("## Starter") < md.index("$15/month") < md.index("Starter features")
    _, md = html_to_markdown("<div><span>$15</span><span>/month</span></div>")
    assert md == "$15/month"
    _, md = html_to_markdown("<h1>Plans</h1><ul><li>One</li><li>Two</li></ul><table><tr><td>A</td><td>$9</td></tr></table>")
    assert md.startswith("# Plans\n\n- One\n\n- Two\n\n| A | $9 |")


def test_discovery_skips_assets_and_non_web_urls():
    sitemap = ("<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>"
               "<url><loc>https://acme.com/hubfs/features/hero.png</loc></url>"
               "<url><loc>https://acme.com/security/shield.svg</loc></url>"
               "<url><loc>https://acme.com/assets/enterprise.js</loc></url>"
               "<url><loc>https://acme.com/security</loc></url><url><loc>ftp://acme.com/pricing</loc></url></urlset>")
    routes = {"https://acme.com/robots.txt": r(ROBOTS_OK + "\nSitemap: https://acme.com/sitemap.xml\n"),
              "https://acme.com/sitemap.xml": r(sitemap)}
    rep = discover_competitor_sources("acme.com", http=client(routes), user_agent=UA, delay=0)
    urls = {s.url for s in rep.sources if s.source_type == SourceType.SITEMAP_PAGE}
    assert urls == {"https://acme.com/security"}
