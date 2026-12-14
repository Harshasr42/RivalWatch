"""Snapshot #138 (306-char manual summary) -> #140 (full pricing page): no false removals, no alerts, no downstream claims."""
from __future__ import annotations

from types import SimpleNamespace

from rivalwatch import store
from rivalwatch.change_detector import REMOVED, norm_tier
from rivalwatch.config import Settings
from rivalwatch.llm_client import FakeLLM
from rivalwatch.pipeline import Pipeline
from rivalwatch.schema import Profile

PRICES = {"Free": 0, "Individual": 7.2, "Professional": 10.4, "Team": 14.4}


def tiers(suffix=""):
    return [{"name": n + suffix, "price": p, "currency": "USD", "period": "month", "included": [], "evidence": f"{n} ${p}"}
            for n, p in PRICES.items()]


OLD_TEXT = "YouCanBookMe pricing summary: Free plan, Individual plan, Professional plan, Team plan."  # manual, short
NEW_TEXT = "".join(f"{n} ${p}/month. Plenty of page copy here. " for n, p in PRICES.items()) * 60  # ~20k chars


def pipe(tmp_path):
    st = Settings(_env_file=None, data_dir=tmp_path, gemini_api_key="", tuned_params_path=None)
    return Pipeline(st, store.make_session_factory(st.db_url), FakeLLM(lambda *_: "{}"))


def run_detect(tmp_path, old_tiers, source="user_snapshot", old_text=OLD_TEXT, new_text=NEW_TEXT):
    p = pipe(tmp_path)
    p.log = lambda *a, **k: None  # no run row in this unit fixture
    prev = SimpleNamespace(profile=Profile.model_validate({"pricing_tiers": old_tiers}).model_dump(),
                           text=old_text, source_type=source)
    new = Profile.model_validate({"pricing_tiers": tiers()})
    _, changes, _ = p._detect_changes(1, 1, prev, new, [], p.params(mode="rule"), None, "sitemap_page", new_text)
    return changes


def test_norm_tier_ignores_plan_suffix():
    assert norm_tier("Free plan") == norm_tier("Free") == norm_tier("FREE  Plan")


def test_manual_summary_baseline_never_yields_removed(tmp_path):
    changes = run_detect(tmp_path, tiers(" plan"))
    assert not [c for c in changes if c.change_type == REMOVED]


def test_manual_summary_with_differently_named_tiers_is_flagged_insufficient(tmp_path):
    old = [{"name": "Starter", "price": 5, "currency": "USD", "period": "month", "included": [], "evidence": "Starter $5"}]
    changes = run_detect(tmp_path, old)
    assert not [c for c in changes if c.change_type == REMOVED]
    assert all("insufficient baseline" in (c.detail or "") for c in changes)  # Added/NO_CHANGE carry the limitation
    assert all((c.confidence_score or 0) <= 0.3 for c in changes if c.change_type != "No meaningful change")


# ---- full chain on stored data: capture -> compare -> alerts / moves -> Ask -> battlecard -> positioning -------------
import time  # noqa: E402
from datetime import timedelta  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from rivalwatch import alerts, ask, moves  # noqa: E402
from rivalwatch.api import create_app  # noqa: E402
from rivalwatch.api_util import Ctx  # noqa: E402
from rivalwatch.change_detector import BASELINE_NOTE  # noqa: E402
from rivalwatch.evidence import change_evidence  # noqa: E402
from rivalwatch.positioning import Matcher  # noqa: E402


def make_world(tmp_path):
    st = Settings(_env_file=None, data_dir=tmp_path, gemini_api_key="", tuned_params_path=None)
    sessions = store.make_session_factory(st.db_url)
    t0 = store.now()
    with sessions() as s:
        c = store.Company(name="Ycbm", base_url="https://ycbm.test")
        s.add(c)
        s.flush()
        pg = store.Page(company_id=c.id, url="https://ycbm.test/pricing", kind="pricing", tracked=True)
        s.add(pg)
        s.flush()
        old = store.Snapshot(page_id=pg.id, url=pg.url, status="ok", source_type="user_snapshot", text=OLD_TEXT,
                             content_hash="a", profile=Profile.model_validate({"pricing_tiers": tiers(" plan")}).model_dump(),
                             fetched_at=t0)
        s.add(old)
        s.flush()
        card = store.Battlecard(company_id=c.id, source="template", created_at=t0 + timedelta(seconds=1),
                                content={"company": "Ycbm", "sections": {}, "evidence": {
                                    "P1.0": {"kind": "profile", "ref_id": old.id}}})
        s.add(card)
        new = store.Snapshot(page_id=pg.id, url=pg.url, status="ok", source_type="sitemap_page", text=NEW_TEXT,
                             content_hash="b", profile=Profile.model_validate({"pricing_tiers": tiers()}).model_dump(),
                             fetched_at=t0 + timedelta(seconds=5))
        s.add(new)
        s.flush()
        # exactly what the live run stored (#388): a Removed change, pending, no confidence, for a tier still on the page
        legacy = store.Change(page_id=pg.id, old_snapshot_id=old.id, new_snapshot_id=new.id, field="pricing_tiers",
                              change_type="Removed", item_key="Free plan", old_value="Free plan: USD 0/month",
                              old_evidence="Free plan", review_status="pending", price_old=0.0)
        flagged = store.Change(page_id=pg.id, old_snapshot_id=old.id, new_snapshot_id=new.id, field="pricing_tiers",
                               change_type="Added", item_key="Team", new_value="Team: USD 14.4/month", new_evidence="Team",
                               review_status="pending", detail=BASELINE_NOTE, low_confidence=True)
        s.add_all([legacy, flagged])
        s.commit()
        ids = {"company": c.id, "card": card.id, "legacy": legacy.id, "flagged": flagged.id, "old": old.id}
    return st, sessions, ids


def test_false_removal_cannot_reach_alerts_moves_ask_or_battlecard(tmp_path):
    st, sessions, ids = make_world(tmp_path)
    ctx = Ctx(settings=st, llm_fn=lambda: None, sessions=lambda: sessions, workspace=lambda: "real")
    with sessions() as s:
        assert change_evidence(s, ids["company"]) == []  # contradicted Removed + unverified Added are both excluded
        alerts.ensure_default_rules(s, st)
        assert alerts.on_changes(s, ctx, [ids["flagged"]]) == []  # unverified: no alert
        assert moves.detect(s, None, ids["company"])["created"] == []
        text = " ".join(c["text"] for c in ask._chunks(s))
        assert "Removed" not in text and "summary: Free plan" not in text
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    card = c.get(f"/companies/{ids['company']}/battlecard").json()
    assert card["staleness"]["stale"] and card["staleness"]["newer_evidence"]
    html = c.get(f"/battlecards/{ids['card']}/export", params={"format": "html"}).text
    assert "Outdated" in html and "out of date" in html


def test_control_same_change_without_the_limitation_does_alert(tmp_path):
    st, sessions, ids = make_world(tmp_path)
    ctx = Ctx(settings=st, llm_fn=lambda: None, sessions=lambda: sessions, workspace=lambda: "real")
    with sessions() as s:
        alerts.ensure_default_rules(s, st)
        ctrl = store.Change(**{**{k: getattr(s.get(store.Change, ids["flagged"]), k) for k in (
            "page_id", "old_snapshot_id", "new_snapshot_id", "field", "change_type", "new_value", "new_evidence",
            "review_status")}, "item_key": "Control"})
        s.add(ctrl)
        s.commit()
        assert alerts.on_changes(s, ctx, [ctrl.id]), "control: the same change without the limitation does alert"
        assert change_evidence(s, ids["company"]), "control: and it is evidence for Ask / moves / battlecards"


def test_finished_run_stream_ends_with_done_and_its_events(tmp_path):
    st, sessions, ids = make_world(tmp_path)
    with sessions() as s:
        r = store.Run(company_id=ids["company"], trigger="manual", status="done", stats={"attempted": 2})
        s.add(r)
        s.flush()
        s.add(store.RunEvent(run_id=r.id, level="info", message="run done", data={"step": "run", "stats": {}}))
        s.commit()
        rid = r.id
    body = TestClient(create_app(st, start_scheduler=False, use_env_llm=False)).get(f"/runs/{rid}/events")
    assert body.status_code == 200 and "event: done" in body.text and "run done" in body.text
    assert "no-transform" in body.headers["cache-control"]


def test_positioning_embed_timeout_falls_back():
    m = Matcher(lambda texts: time.sleep(2), timeout=0.2)
    t = time.monotonic()
    m.prepare(["a feature", "another"])
    assert time.monotonic() - t < 1.0 and "timed out" in m.error and m.mode == "jaccard"


def test_unread_count_route_is_registered(tmp_path):
    st = Settings(_env_file=None, data_dir=tmp_path, gemini_api_key="", tuned_params_path=None)
    app = create_app(st, start_scheduler=False, use_env_llm=False)
    assert "/alerts/unread-count" in app.openapi()["paths"]
    assert TestClient(app).get("/alerts/unread-count").json() == {"count": 0}


def test_ask_marks_superseded_capture_as_not_current(tmp_path):
    st, sessions, ids = make_world(tmp_path)
    with sessions() as s:
        ask.reindex(s, None)
        by_snap = {c.source_id: c for c in s.scalars(select(store.EvidenceChunk)) if c.source_type == "snapshot"}
        new_id = max(by_snap)
        assert ask.cite(s, 1.0, by_snap[ids["old"]])["superseded"] is True
        assert ask.cite(s, 1.0, by_snap[ids["old"]])["verification"] == "downgraded"
        assert ask.cite(s, 1.0, by_snap[new_id])["superseded"] is False
