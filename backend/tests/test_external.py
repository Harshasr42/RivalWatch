"""Feature 18: connectors (recorded responses + mocked transport), entity resolution, reliability, dedupe, service,
grounding cap, Company 360, timeline, feeds into moves/alerts/Ask. No network."""
import json
from pathlib import Path

import httpx
from conftest import ctx_for
from evaluation.eval_connectors import run_split
from fastapi.testclient import TestClient
from sqlalchemy import select

from rivalwatch import ask, moves, store
from rivalwatch.api import create_app
from rivalwatch.errors import Err
from rivalwatch.external import grounding
from rivalwatch.external.base import CompanyCtx, Http, MockHttp, RawItem
from rivalwatch.external.connectors import GDELT, HackerNews
from rivalwatch.external.dedupe import canonical
from rivalwatch.external.entity_resolution import resolve
from rivalwatch.external.reliability import score
from rivalwatch.external.service import company_360, refresh, timeline

MOCKS = Path(__file__).resolve().parents[2] / "evaluation" / "fixtures" / "tuning" / "connectors" / "ledgerly"


def test_er_and_dedupe_on_tuning_mocks():
    r = run_split("tuning")
    assert r["entity_resolution"]["accuracy"] == 1.0 and r["dedupe_pairwise"]["f1"] == 1.0
    assert r["event_type_accuracy"]["accuracy"] == 1.0


def test_resolution_rules():
    c = CompanyCtx(1, "Ledgerly", "ledgerly.com", [], ["accounting software"])
    assert resolve(RawItem("gdelt", "news", "https://x.com/a", "Ledgerly raises $5M"), c).status == "matched"
    assert resolve(RawItem("gdelt", "news", "https://x.com/b", "Ledgerly Hotel opens in Porto"), c).status != "matched"
    wd = RawItem("wikidata", "fact", "https://w/Q1", "Ledgerly", entity_url="https://other.org")
    assert resolve(wd, c).status == "discarded"
    common = CompanyCtx(2, "Linear", "linear.app", [], ["issue tracking"])
    assert resolve(RawItem("gdelt", "news", "https://x.com/c", "Linear raises prices of steel"), common).status != "matched"


def test_reliability_tiers():
    assert score("gnews", "https://news.google.com/x", "https://techcrunch.com", "a.com")[0] == "major_news"
    assert score("gdelt", "https://blog.a.com/post", None, "a.com")[0] == "official"
    assert score("hn", "https://x.org", None, "a.com")[0] == "social"
    assert score("gdelt", "https://medium.com/p", None, "a.com")[0] == "blog"
    assert canonical("https://www.A.com/x/?utm_source=t&id=2") == canonical("http://a.com/x?id=2")


def test_live_connectors_over_mocked_transport(settings, tmp_path):
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        if "gdeltproject" in req.url.host:
            return httpx.Response(200, text=(MOCKS / "gdelt.json").read_text("utf-8"))
        if req.url.host == "hn.algolia.com":
            return httpx.Response(429 if len(seen) == 2 else 200, text=(MOCKS / "hn.json").read_text("utf-8"))
        return httpx.Response(404)

    http = Http(settings, cache_dir=tmp_path, transport=httpx.MockTransport(handler))
    c = CompanyCtx(1, "Ledgerly", "ledgerly.com")
    g = GDELT().fetch(c, http).value
    assert len(g) == 4 and g[0].published_at.year == 2026
    assert seen[0].headers["user-agent"].startswith("RivalWatchBot")
    hn = HackerNews().fetch(c, http).value  # first HN call gets 429 -> backoff + retry
    assert len(hn) == 2 and hn[1].native_id == "hn:44900002"
    before = len(seen)
    GDELT().fetch(c, http)  # served from the on-disk cache
    assert len(seen) == before and http.stats["cache_hits"] == 1


def test_grounding_is_off_and_capped(world, monkeypatch):
    st, sessions, _ = world
    assert grounding.Grounding().available(st)[0] is False
    on = st.model_copy(update={"gemini_api_key": "k", "grounding_enabled": True, "grounding_monthly_cap": 1})
    payload = {"text": json.dumps([{"event_type": "funding", "title": "Ledgerly raises $12M", "date": "2026-09-02",
                                    "summary": "s", "source_url": "https://techcrunch.com/l"},
                                   {"event_type": "launch", "title": "Invented", "source_url": "https://fake.example"}]),
               "chunks": [{"uri": "https://techcrunch.com/l", "title": "TechCrunch"}]}
    with sessions() as s:
        con = grounding.Grounding(s, caller=lambda prompt: __import__("rivalwatch.errors").errors.Ok(payload))
        http = Http(on, cache_dir=st.cache_dir)
        items = con.fetch(CompanyCtx(1, "Ledgerly", "ledgerly.com"), http).value
        assert [i.title for i in items] == ["Ledgerly raises $12M"]  # uncited event dropped
        assert grounding.usage(s) == 1
        capped = con.fetch(CompanyCtx(1, "Ledgerly", "ledgerly.com"), http)
        assert isinstance(capped, Err) and capped.kind == "capped" and grounding.usage(s) == 1


def test_refresh_persists_items_facts_coverage_and_feeds(world):
    st, sessions, ids = world
    with sessions() as s:
        c = s.get(store.Company, ids["ledgerly"])
        c.domain = "ledgerly.com"
        s.commit()
        ctx = ctx_for(st, sessions)
        out = refresh(s, c, MockHttp(MOCKS, st), ctx)
        assert out["resolution"]["matched"] >= 9 and out["alerts"]  # funding/leadership/launch -> alerts
        cov = {x["source"]: x["status"] for x in out["coverage"]}
        assert cov["gdelt"] == "ok" and cov["reddit"] == "needs_key" and cov["grounding"] == "needs_key"
        again = refresh(s, c, MockHttp(MOCKS, st), ctx)
        assert again["new_items"] == []  # upsert, no duplicates
        prim = s.scalars(select(store.ExternalItem).where(store.ExternalItem.event_type == "funding",
                                                          store.ExternalItem.is_primary.is_(True))).all()
        assert len(prim) == 1 and len(prim[0].also_reported_by) == 2  # 3 sources, 1 story
        c360 = company_360(s, c.id)
        assert c360["facts"]["founded"][0]["value"] == "2019" and c360["facts"]["hq"][0]["value"] == "Bengaluru"
        assert c360["events"] and c360["tech_activity"] and c360["coverage"]["checked"] >= 4
        assert c360["possible_matches"]  # the Ledgerly Hotel story asks for confirmation
        assert c360["sentiment"]["negative"] >= 1  # outage thread
        mv = moves.detect(s, None, c.id)
        types = {m.type for m in s.scalars(select(store.Move).where(store.Move.id.in_(mv["created"])))}
        assert {"funding_event", "leadership_event"} <= types
        assert any(e["type"] == "external" for e in timeline(s, c.id))
        ask.reindex(s, None)
        hit = ask.ask(s, None, "Ledgerly funding raised Series A")
        assert any(x["source_type"] == "external" for x in hit["citations"])


def test_external_api_review_and_connectors(world):
    st, sessions, ids = world
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    cons = c.get("/connectors").json()
    assert {x["name"] for x in cons["connectors"]} >= {"grounding", "gdelt", "gnews", "wikidata", "github", "hn", "reddit"}
    assert cons["grounding_usage"]["cap"] == st.grounding_monthly_cap
    with sessions() as s:
        co = s.get(store.Company, ids["ledgerly"])
        co.domain = "ledgerly.com"
        s.commit()
        refresh(s, co, MockHttp(MOCKS, st), ctx_for(st, sessions))
        possible = s.scalars(select(store.ExternalItem).where(store.ExternalItem.resolution == "possible")).first()
    r = c.post(f"/external/{possible.id}/review", json={"action": "reject"}).json()
    assert r["review_status"] == "rejected"
    assert c.get(f"/companies/{ids['ledgerly']}/360").json()["possible_matches"] == []
    assert c.get(f"/companies/{ids['ledgerly']}/timeline").status_code == 200


def test_contact_goes_only_to_wikimedia(settings, tmp_path):
    seen = {}

    def handler(req: httpx.Request):
        seen[req.url.host] = req.headers["user-agent"]
        return httpx.Response(200, text="{}")

    st = settings.model_copy(update={"contact_email": "me@example.org"})
    http = Http(st, cache_dir=tmp_path, transport=httpx.MockTransport(handler))
    http.get("https://www.wikidata.org/w/api.php", "wd")
    http.get("https://hn.algolia.com/api/v1/search", "hn")
    assert "me@example.org" in seen["www.wikidata.org"] and "me@example.org" not in seen["hn.algolia.com"]


def test_grounding_accepts_redirect_chunks_by_domain():
    redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AbC123"
    payload = {"text": "```json\n" + json.dumps([
        {"event_type": "funding", "title": "Ledgerly raises $12M", "source_url": "https://www.techcrunch.com/2026/l"},
        {"event_type": "launch", "title": "Invented", "source_url": "https://made-up.example/x"}]) + "\n```",
        "chunks": [{"uri": redirect, "title": "techcrunch.com"}]}
    items = grounding.parse(payload)
    assert [i.title for i in items] == ["Ledgerly raises $12M"]
    assert items[0].raw["grounding_uri"] == redirect


def test_statuspage_incidents_and_no_status_page(tmp_path):
    import json as _json

    from rivalwatch.external.base import CompanyCtx, MockHttp
    from rivalwatch.external.connectors import StatusPage

    (tmp_path / "statuspage.json").write_text(_json.dumps({"incidents": [{
        "id": "abc", "name": "Elevated API errors", "status": "resolved", "impact": "major",
        "created_at": "2026-11-02T10:00:00Z", "shortlink": "https://stspg.io/abc",
        "incident_updates": [{"body": "We are investigating."}], "components": [{"name": "API"}]}]}), "utf-8")
    items = StatusPage().fetch(CompanyCtx(1, "Acme", "acme.com"), MockHttp(tmp_path)).value
    assert len(items) == 1 and items[0].kind == "incident" and "Acme incident" in items[0].title
    assert "major" in items[0].summary and items[0].raw["components"] == ["API"]
    empty = tmp_path / "none"
    empty.mkdir()
    assert StatusPage().fetch(CompanyCtx(1, "Acme", None), MockHttp(empty)).value == []
