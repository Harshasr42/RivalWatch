"""Multi-lane wiring: RSS/ATS pages in runs, source discovery on company create, manual snapshot / browser capture,
grounded Ask labels. All network is httpx.MockTransport or a fake; no browser."""
from __future__ import annotations

import contextlib
import json
import re

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from rivalwatch import ask, hiring, store
from rivalwatch.api import create_app
from rivalwatch.collector import PoliteDelay, RobotsPolicy
from rivalwatch.errors import Err, PageStatus
from rivalwatch.ingest import AtsJobsConnector, ConnectorRegistry, RssChangelogConnector
from rivalwatch.ingest.connectors.ats import parse_target
from rivalwatch.ingest.models import DiscoveredSource, DiscoveryReport, SourceType
from rivalwatch.llm_client import FakeLLM
from rivalwatch.pipeline import SKIP_MSG, Pipeline

GH = "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"
FEED = "https://acme.com/feed"
RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>Acme</title>
<item><title>v2.0</title><link>https://acme.com/c/2</link><pubDate>Mon, 01 Jan 2026</pubDate>
<description>New SSO</description></item></channel></rss>"""


def jobs(*titles: str) -> dict:
    return {"jobs": [{"title": t, "location": {"name": "Remote"}, "departments": [{"name": "Engineering"}],
                      "absolute_url": f"https://boards.greenhouse.io/acme/jobs/{i}"} for i, t in enumerate(titles)]}


def lanes_for(routes: dict):
    def handler(req: httpx.Request) -> httpx.Response:
        hit = routes.get(str(req.url))
        if hit is None:
            return httpx.Response(404)
        return httpx.Response(200, json=hit) if isinstance(hit, dict) else httpx.Response(200, text=hit)

    def factory():
        http = httpx.Client(transport=httpx.MockTransport(handler))
        robots, delay = RobotsPolicy("RivalWatchBot/test", 2, client=http), PoliteDelay(0)
        reg = ConnectorRegistry()
        reg.register(RssChangelogConnector(http, robots, delay))
        reg.register(AtsJobsConnector(http, robots, delay))
        return contextlib.nullcontext(reg)
    return factory


def no_browser(_screenshots):
    raise AssertionError("Playwright must not start for feed / ATS-only runs")


def test_parse_target_accepts_discovered_api_urls():
    assert parse_target(GH) == ("greenhouse", "acme")
    assert parse_target("https://api.lever.co/v0/postings/acme?mode=json") == ("lever", "acme")
    assert parse_target("https://api.ashbyhq.com/posting-api/job-board/acme") == ("ashby", "acme")


def test_run_collects_feed_and_ats_lanes_and_diffs_jobs(settings):
    sessions = store.make_session_factory(settings.db_url)
    routes = {GH: jobs("Senior Backend Engineer"), FEED: RSS}
    pipe = Pipeline(settings, sessions, None, collector_factory=no_browser, lane_factory=lanes_for(routes))
    with sessions() as s:
        c = store.Company(name="Acme", base_url="https://acme.com")
        s.add(c)
        s.flush()
        s.add_all([store.Page(company_id=c.id, url=GH, kind="careers", tracked=True, source_type="ats_jobs"),
                   store.Page(company_id=c.id, url=FEED, kind="changelog", tracked=True, source_type="rss_changelog")])
        s.commit()
        cid = c.id
    first = pipe.execute(pipe.create_run(cid))
    assert first["ok"] == 1 and first["extraction_failure"] == 1  # ATS is deterministic; the feed needs a model key
    routes[GH] = jobs("Senior Backend Engineer", "Staff Platform Engineer")
    second = pipe.execute(pipe.create_run(cid))
    assert second["ok"] == 1 and second["model_calls"] == 0
    with sessions() as s:
        snaps = list(s.scalars(select(store.Snapshot).order_by(store.Snapshot.id)))
        assert {x.source_type for x in snaps} == {"ats_jobs", "rss_changelog"}
        assert all(x.collection_status == "fetched" for x in snaps)
        added = [ch for ch in s.scalars(select(store.Change)) if ch.change_type == "Added"]
        assert [ch.item_key for ch in added] == ["Staff Platform Engineer"]
        assert added[0].source_type == "ats_jobs" and added[0].impact_severity in ("low", "medium", "high", "critical")
        h = hiring.company_hiring(s, cid)
    assert h["series"][-1]["by_seniority"] == {"senior": 1, "staff": 1}
    assert {r["seniority"] for r in h["current_roles"]} == {"senior", "staff"}
    assert all(r["source_type"] == "ats_jobs" for r in h["current_roles"])


def test_blocked_lane_is_recorded_not_retried(settings):
    sessions = store.make_session_factory(settings.db_url)
    pipe = Pipeline(settings, sessions, None, collector_factory=no_browser, lane_factory=lanes_for({}))
    with sessions() as s:
        c = store.Company(name="Acme", base_url="https://acme.com")
        s.add(c)
        s.flush()
        s.add(store.Page(company_id=c.id, url=GH, kind="careers", tracked=True, source_type="ats_jobs"))
        s.commit()
        cid = c.id
    assert pipe.execute(pipe.create_run(cid))["collection_failure"] == 1
    with sessions() as s:
        snap = s.scalars(select(store.Snapshot)).one()
        assert snap.collection_status == "http_blocked" and "404" in snap.reason


def fake_discovery(domain: str) -> DiscoveryReport:
    return DiscoveryReport(domain=domain, user_agent="t", robots_status="found", sources=[
        DiscoveredSource(source_type=SourceType.SITEMAP_PAGE, url=f"https://{domain}/pricing", kind="pricing", evidence="sm"),
        DiscoveredSource(source_type=SourceType.RSS_CHANGELOG, url=f"https://{domain}/feed", kind="feed", evidence="rss"),
        DiscoveredSource(source_type=SourceType.ATS_JOBS, url=GH, kind="greenhouse", evidence="board")])


def test_create_company_discovers_sources_as_untracked_pages(settings):
    c = TestClient(create_app(settings, start_scheduler=False, use_env_llm=False, discover_sources_fn=fake_discovery))
    r = c.post("/companies", json={"name": "Acme", "base_url": "https://www.acme.com", "discover_sources": True}).json()
    assert r["discovery"]["ok"] and len(r["discovery"]["added"]) == 3
    pages = c.get(f"/companies/{r['id']}").json()["pages"]
    assert {(p["source_type"], p["kind"], p["tracked"]) for p in pages} == {
        ("sitemap_page", "pricing", False), ("rss_changelog", "changelog", False), ("ats_jobs", "careers", False)}
    assert all(p["latest"] is None for p in pages)
    again = c.post(f"/companies/{r['id']}/sources/discover").json()
    assert again["added"] == []  # idempotent
    plain = c.post("/companies", json={"name": "B", "base_url": "https://b.com"}).json()
    assert "discovery" not in plain  # opt-in only


def profile_for(prompt: str) -> str:
    price = 59 if "USD 59" in prompt else 49
    ev = f"Pro plan costs USD {price} per month."
    return json.dumps({"value_proposition": None, "target_market": None, "features": [], "open_roles": [],
                       "pricing_tiers": [{"name": "Pro", "price": price, "currency": "USD", "period": "month",
                                          "included": [], "evidence": ev, "self_confidence": 0.9}]})


def test_manual_snapshot_runs_pipeline_and_capture_needs_token(settings):
    settings.capture_token = "t" * 24
    c = TestClient(create_app(settings, llm=FakeLLM(profile_for), start_scheduler=False, use_env_llm=False))
    cid = c.post("/companies", json={"name": "Acme", "base_url": "https://acme.com"}).json()["id"]
    url = "https://www.acme.com/pricing"
    first = c.post("/snapshots/manual", json={"url": url, "content": "<html><body><h1>Pricing</h1>"
                                                                     "<p>Pro plan costs USD 49 per month.</p></body></html>"})
    assert first.status_code == 201, first.text
    f = first.json()
    assert f["company_id"] == cid and f["status"] == "ok" and f["snapshot"]["source_type"] == "user_snapshot"
    body = {"url": url, "content": "Pricing\nPro plan costs USD 59 per month."}
    assert c.post("/api/snapshots/manual", json=body).status_code == 401
    assert c.post("/api/snapshots/manual", json=body, headers={"Authorization": "Bearer wrong-token-xxxxxxxx"}).status_code == 401
    pre = c.options("/api/snapshots/manual", headers={"Origin": "https://acme.com", "Access-Control-Request-Method": "POST"})
    assert pre.status_code == 204 and pre.headers["access-control-allow-origin"] == "*"
    second = c.post("/api/snapshots/manual", json=body, headers={"Authorization": f"Bearer {settings.capture_token}"})
    assert second.status_code == 201, second.text
    s2 = second.json()
    assert s2["page_id"] == f["page_id"] and s2["meaningful_changes"] >= 1
    ch = next(x for x in s2["changes"] if x["field"] == "pricing_tiers")
    assert ch["source_type"] == "user_snapshot" and ch["after_snippet"] == "Pro plan costs USD 59 per month."
    assert c.post("/snapshots/manual", json={"url": "https://nobody.example/x", "content": "hi"}).status_code == 404
    assert c.post("/snapshots/manual", json={"url": url, "content": "   "}).status_code == 422


def test_run_now_skips_manual_capture_pages(settings):
    """Pages only the extension can update are skipped by server runs: no fetch, no new snapshot, neutral event."""
    sessions = store.make_session_factory(settings.db_url)
    asked: list[str] = []

    class FakeCollector:
        def collect(self, url):
            asked.append(url)
            return Err(PageStatus.ROBOTS_BLOCKED, "disallowed by robots.txt")

    pipe = Pipeline(settings, sessions, None, collector_factory=lambda _s: contextlib.nullcontext(FakeCollector()))
    blocked, manual_lane, open_ = "https://help.acme.com/a", "https://acme.com/m", "https://acme.com/pricing"
    with sessions() as s:
        c = store.Company(name="Acme", base_url="https://acme.com")
        s.add(c)
        s.flush()
        pages = [store.Page(company_id=c.id, url=u, kind="other", tracked=True, source_type=lane)
                 for u, lane in ((blocked, "web_page"), (manual_lane, "user_snapshot"), (open_, "web_page"))]
        s.add_all(pages)
        s.flush()
        s.add_all([store.Snapshot(page_id=pages[0].id, url=blocked, status="robots_blocked"),
                   store.Snapshot(page_id=pages[0].id, url=blocked, status="ok", profile={}, source_type="user_snapshot",
                                  content_hash="h")])
        s.commit()
        cid, pid = c.id, pages[0].id
    stats = pipe.execute(run_id := pipe.create_run(cid))
    assert stats["skipped"] == 2 and stats["attempted"] == 1 and stats["robots_blocked"] == 1
    assert asked == [open_]
    with sessions() as s:
        assert store.latest_profile_snapshot(s, pid).source_type == "user_snapshot"
        assert len(list(s.scalars(select(store.Snapshot).where(store.Snapshot.page_id == pid)))) == 2
        ev = s.scalars(select(store.RunEvent).where(store.RunEvent.run_id == run_id, store.RunEvent.page_id == pid,
                                                    store.RunEvent.message == SKIP_MSG)).one()
        assert ev.level == "info" and ev.data["status"] == "skipped"


def test_capture_disabled_without_token(settings):
    c = TestClient(create_app(settings, start_scheduler=False, use_env_llm=False))
    r = c.post("/api/snapshots/manual", json={"url": "https://acme.com", "content": "x"}, headers={"Authorization": "Bearer x"})
    assert r.status_code == 503


def test_ask_labels_and_verification(world):
    _, sessions, _ = world
    with sessions() as s:
        ask.reindex(s, None)
        chunks = {c.source_type: c for c in s.scalars(select(store.EvidenceChunk))}
        assert "change" in chunks  # detected changes are now retrievable evidence
        cit = ask.cite(s, 1.0, chunks["change"])
        assert re.fullmatch(r"\[\w+ [\w ]+, \d{4}-\d{2}-\d{2}\]", cit["label"]) and cit["verification"] == "verified"


def test_approving_a_suggestion_discovers_and_tracks_its_pages(settings):
    sessions = store.make_session_factory(settings.db_url)
    with sessions() as s:
        sug = store.CompetitorSuggestion(name="Rival", url="https://rival.com/", reason="overlaps", verification={"ok": True})
        s.add(sug)
        s.commit()
        sid = sug.id
    c = TestClient(create_app(settings, start_scheduler=False, use_env_llm=False, discover_sources_fn=fake_discovery))
    r = c.post(f"/competitors/suggestions/{sid}", json={"action": "approve"}).json()
    assert r["status"] == "approved" and r["company_id"]
    pages = c.get(f"/companies/{r['company_id']}").json()["pages"]
    assert len(pages) == 3 and all(p["tracked"] for p in pages)  # discovered and tracked, so extraction runs
    assert c.post(f"/competitors/suggestions/{sid}", json={"action": "approve"}).status_code == 409
