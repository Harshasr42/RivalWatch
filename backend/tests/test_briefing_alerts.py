"""Feature 14 (weekly briefing) and feature 15 (alerts)."""
import json
import re

from conftest import ctx_for
from fastapi.testclient import TestClient
from sqlalchemy import select

from rivalwatch import alerts, moves, store
from rivalwatch.api import create_app
from rivalwatch.llm_client import FakeLLM


def test_digest_briefing_cites_everything_and_exports(world):
    st, sessions, ids = world
    with sessions() as s:
        moves.detect(s, None, ids["ledgerly"])
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    b = c.post("/briefings", json={"days": 7}).json()
    secs = b["content"]["sections"]
    lines = [ln for v in secs.values() for ln in v]
    assert b["source"] == "digest" and lines and secs["moves"] and secs["hiring"]
    assert all(ln["citations"] and set(ln["citations"]) <= set(b["content"]["evidence"]) for ln in lines)
    md = c.get(f"/briefings/{b['id']}/export", params={"format": "md"}).text
    assert "## Sources" in md and "Ledgerly" in md
    assert c.get("/briefings/latest").json()["id"] == b["id"]


def test_llm_briefing_validated(world):
    st, _, _ = world

    def responder(prompt):
        refs = re.findall(r"^\[([CXM]\d+)\]", prompt, re.M)
        return json.dumps({"summary": [{"text": "Ledgerly raised Pro prices.", "citations": refs[:1]}],
                           "actions": [{"text": "Call Ledgerly Pro customers.", "citations": refs[:1]}]})

    c = TestClient(create_app(st, llm=FakeLLM(responder), start_scheduler=False, use_env_llm=False))
    b = c.post("/briefings", json={"days": 7}).json()
    assert b["source"] == "llm" and b["content"]["sections"]["summary"]


def test_alert_rules_fire_once_with_channel_status(world):
    st, sessions, ids = world
    with sessions() as s:
        alerts.ensure_default_rules(s)
        rule = s.scalars(select(store.AlertRule).where(store.AlertRule.kind == "pricing_change")).one()
        rule.channels = ["in_app", "telegram", "email"]
        s.add(store.AlertRule(name="Anything Ledgerly", kind="competitor", company_id=ids["ledgerly"]))
        s.commit()
        ch_ids = list(s.scalars(select(store.Change.id)))
        ctx = ctx_for(st, sessions)
        made = alerts.on_changes(s, ctx, ch_ids)
        assert made
        pricing = s.scalars(select(store.Alert).where(store.Alert.rule_id == rule.id)).all()
        assert pricing and all("Evidence" in a.body for a in pricing)
        d = pricing[0].deliveries
        assert d["in_app"] == "stored" and d["telegram"].startswith("not_configured")
        assert d["email"].startswith("not_configured")
        assert alerts.on_changes(s, ctx, ch_ids) == []  # never twice for the same rule + item
        mv = moves.detect(s, None, ids["ledgerly"])["created"]
        assert alerts.on_moves(s, ctx, mv)  # competitor rule covers moves too


def test_alerts_api_and_offline_demo_channels(world):
    st, sessions, _ = world
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    r = c.get("/alert-rules").json()
    assert len(r["rules"]) == 3 and r["channels"]["in_app"]["enabled"] and not r["channels"]["telegram"]["enabled"]
    assert c.post("/alert-rules", json={"name": "x", "kind": "competitor"}).status_code == 422
    assert c.post("/alerts/test", json={"channel": "telegram"}).json()["result"].startswith("not_configured")
    configured = st.model_copy(update={"telegram_bot_token": "t", "telegram_chat_id": "1"})
    assert alerts.send_telegram(configured, "x", online=False).startswith("skipped")


def test_default_rules_use_configured_channels_and_app_jobs_scheduled(world, monkeypatch):
    st, sessions, _ = world
    st.telegram_bot_token, st.telegram_chat_id = "t", "c"
    with sessions() as s:
        s.query(store.AlertRule).delete()
        s.commit()
        alerts.ensure_default_rules(s, st)
        assert {tuple(r.channels) for r in s.query(store.AlertRule)} == {("in_app", "telegram")}
    st.telegram_bot_token = ""
    with TestClient(create_app(st, start_scheduler=True)) as c:
        jobs = {j["id"] for j in c.get("/settings").json().get("schedules", [])}
    assert {"briefing-weekly", "external-daily"} <= jobs


def test_weekly_briefing_job_builds_and_delivers(world):
    from rivalwatch.api import weekly_briefing

    st, sessions, _ = world
    bid = weekly_briefing(ctx_for(st, sessions))
    with sessions() as s:
        assert s.get(store.Briefing, bid) is not None


def test_unverified_price_loss_raises_no_alert_and_is_not_evidence(world):
    from rivalwatch.evidence import change_evidence

    st, sessions, ids = world
    with sessions() as s:
        alerts.ensure_default_rules(s)
        before = len(change_evidence(s, ids["ledgerly"]))
        priced = list(s.scalars(select(store.Change).where(store.Change.field == "pricing_tiers",
                                                            store.Change.price_new.is_not(None))))
        assert priced
        for ch in priced:  # a capture that lost the price: number -> nothing, low confidence
            ch.price_old, ch.price_new, ch.price_pct, ch.low_confidence = ch.price_new, None, None, True
        s.commit()
        assert len(change_evidence(s, ids["ledgerly"])) < before
        made = alerts.on_changes(s, ctx_for(st, sessions), [c.id for c in priced])
        assert made == []
        priced[0].review_status = "confirmed"  # a reviewer who checked the page can still make it count
        s.commit()
        assert alerts.on_changes(s, ctx_for(st, sessions), [priced[0].id])


def test_unread_count_is_the_true_total_not_the_page(world):
    st, sessions, _ = world
    with sessions() as s:
        alerts.ensure_default_rules(s)
        rule = s.scalars(select(store.AlertRule)).first()
        s.add_all([store.Alert(rule_id=rule.id, title=f"a{i}", body="b", ref_type="change", ref_id=i, read=i % 6 == 0)
                   for i in range(150)])
        s.commit()
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    assert len(c.get("/alerts", params={"unread": True}).json()) == 100  # the list is capped ...
    assert c.get("/alerts/unread-count").json()["count"] == 150 - 25  # ... the count is not


def test_regenerating_a_briefing_for_the_same_period_updates_it(world):
    st, _, _ = world
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    a = c.post("/briefings", json={"days": 7}).json()
    b = c.post("/briefings", json={"days": 7}).json()
    assert a["id"] == b["id"] and len(c.get("/briefings").json()) == 1
    other = c.post("/briefings", json={"days": 30}).json()  # a different period is a different briefing
    assert other["id"] != a["id"] and len(c.get("/briefings").json()) == 2
    assert c.get("/briefings/latest").json()["id"] == other["id"]


def test_clear_read_keeps_unread_and_mark_all_read_covers_every_alert(world):
    st, sessions, _ = world
    with sessions() as s:
        alerts.ensure_default_rules(s)
        rule = s.scalars(select(store.AlertRule)).first()
        s.add_all([store.Alert(rule_id=rule.id, title=f"a{i}", body="b", ref_type="change", ref_id=i, read=i % 2 == 0)
                   for i in range(150)])
        s.commit()
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    assert c.delete("/alerts/read").json() == {"deleted": 75}
    assert c.get("/alerts/unread-count").json()["count"] == 75  # unread alerts survive
    assert c.post("/alerts/read-all").json() == {"updated": 75}  # beyond the 100-row list cap
    assert c.get("/alerts/unread-count").json()["count"] == 0
