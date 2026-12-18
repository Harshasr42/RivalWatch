"""Increment B: ranked alerts (explainable score), feedback, digest, immediate threshold, priorities API."""
from conftest import ctx_for
from fastapi.testclient import TestClient
from sqlalchemy import select

from rivalwatch import alerts, ranking, store
from rivalwatch.api import create_app


def cand(**kw) -> ranking.Candidate:
    base = dict(company_id=1, topic="pricing", severity="high", text="Pro plan price", trust=1.0, confidence=0.9,
                key="pricing|pricing_tiers|Pro")
    return ranking.Candidate(**{**base, **kw})


def test_score_is_monotonic_in_each_part(world):
    st, sessions, _ = world
    with sessions() as s:
        prio = ranking.priorities(s)
        sc = lambda **kw: ranking.score(s, cand(**kw), prio, [])[0]  # noqa: E731
        assert sc(severity="low") < sc(severity="medium") < sc(severity="high") < sc(severity="critical")
        assert sc(trust=0.3) < sc(trust=0.9)
        assert sc(confidence=0.2) < sc(confidence=0.8)
        assert sc(topic="hiring") < sc(topic="pricing")  # default topic weights: pricing 1.0 > hiring 0.3
        assert sc(text="nothing") < ranking.score(s, cand(text="adds SSO to Pro"), {**prio, "keywords": ["SSO"]}, [])[0]
        total, parts = ranking.score(s, cand(), prio, [])
        assert 0 <= total <= 1 and {"severity", "relevance", "trust", "confidence", "novelty", "feedback"} <= set(parts)


def _fire_all(world):
    st, sessions, ids = world
    with sessions() as s:
        ctx = ctx_for(st, sessions)
        alerts.on_changes(s, ctx, list(s.scalars(select(store.Change.id))))
        return list(s.scalars(select(store.Alert)))


def test_alerts_store_score_parts_and_delivery(world):
    made = _fire_all(world)
    assert made and all(a.score is not None and a.score_parts and a.delivery in ("immediate", "digest", "inbox")
                        for a in made)
    for a in made:  # only immediate alerts were pushed to channels; the rest are stored or queued
        if a.delivery != "immediate":
            assert all(v == "stored" or v.startswith("queued") for v in a.deliveries.values())


def test_novelty_drops_for_a_repeat_of_the_same_item(world):
    st, sessions, _ = world
    with sessions() as s:
        c = cand(company_id=None, key="pricing|pricing_tiers|Unique")
        assert ranking.is_novel(s, c)
        s.add(store.Alert(company_id=None, title="t", body="b", ref_type="change", ref_id=999, dedupe_key=c.key))
        s.commit()
        assert not ranking.is_novel(s, c)


def test_not_relevant_feedback_lowers_the_same_topic_only(world):
    st, sessions, ids = world
    made = _fire_all(world)
    a = next(x for x in made if x.topic == "pricing")
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    with sessions() as s:
        prio = ranking.priorities(s)
        before = ranking.score(s, cand(company_id=a.company_id), prio, [])[0]
        other_before = ranking.score(s, cand(company_id=a.company_id, topic="product"), prio, [])[0]
    assert c.post(f"/alerts/{a.id}/feedback", json={"relevant": False}).status_code == 422  # reason required
    for _ in range(2):
        r = c.post(f"/alerts/{a.id}/feedback", json={"relevant": False, "reason": "cosmetic"})
        assert r.status_code == 201
    assert r.json()["feedback_factor"] < 1
    with sessions() as s:
        after = ranking.score(s, cand(company_id=a.company_id), prio, [])[0]
        other_after = ranking.score(s, cand(company_id=a.company_id, topic="product"), prio, [])[0]
    assert after < before and other_after == other_before
    c.delete("/alerts/read")  # clearing the inbox keeps the learning
    with sessions() as s:
        assert ranking.feedback_factor(s, a.company_id, "pricing")[1]["not_relevant"] == 2


def test_threshold_and_digest_sent_once(world):
    st, sessions, _ = world
    st.alert_immediate_min = 1.01  # nothing is pushed immediately
    made = _fire_all(world)
    assert made and all(a.delivery in ("digest", "inbox") for a in made)
    queued = [a for a in made if a.delivery == "digest"]
    assert queued
    with sessions() as s:
        ctx = ctx_for(st, sessions)
        out = alerts.send_digest(s, ctx, force=True)
        assert out["sent"] == len(queued)
        assert alerts.send_digest(s, ctx, force=True)["sent"] == 0  # each alert is in one digest only
        assert all(a.digest_sent_at for a in s.scalars(select(store.Alert).where(store.Alert.delivery == "digest")))


def test_weekly_digest_waits_seven_days(world):
    st, sessions, _ = world
    with sessions() as s:
        base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).one()
        base.priorities = {"delivery": {"mode": "digest", "frequency": "weekly"}}
        s.merge(store.Setting(key=alerts.DIGEST_KEY, value=store.now().isoformat()))
        s.commit()
        assert alerts.send_digest(s, ctx_for(st, sessions))["skipped"] == "weekly digest not due"


def test_digest_mode_never_pushes_immediately(world):
    st, sessions, _ = world
    with sessions() as s:
        base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).one()
        base.priorities = {"delivery": {"mode": "digest", "frequency": "daily"}}
        s.commit()
    assert all(a.delivery != "immediate" for a in _fire_all(world))


def test_priorities_api_roundtrip_and_validation(world):
    st, sessions, ids = world
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    got = c.get("/priorities").json()
    assert got["has_baseline"] and got["topics"]["pricing"] == 1.0 and "cosmetic" in got["reasons"]
    body = {"topics": {"hiring": 0.9}, "keywords": ["SSO"], "competitors": {str(ids["ledgerly"]): 1.5},
            "delivery": {"mode": "digest", "frequency": "weekly"}}
    r = c.put("/priorities", json=body).json()
    assert r["topics"]["hiring"] == 0.9 and r["topics"]["pricing"] == 1.0 and r["delivery"]["mode"] == "digest"
    assert c.put("/priorities", json={"topics": {"hiring": 2}}).status_code == 422
    assert c.put("/priorities", json={"competitors": {"99999": 1}}).status_code == 422
    alerts_sorted = c.get("/alerts").json()
    assert [a["score"] for a in alerts_sorted] == sorted((a["score"] for a in alerts_sorted), reverse=True)


def test_two_matching_rules_make_one_alert_with_both_channels(world):
    st, sessions, ids = world
    with sessions() as s:
        alerts.ensure_default_rules(s)
        s.add(store.AlertRule(name="Ledgerly anything", kind="competitor", company_id=ids["ledgerly"],
                              channels=["in_app", "email"]))
        s.commit()
    made = _fire_all(world)
    keys = [(a.ref_type, a.ref_id) for a in made]
    assert len(keys) == len(set(keys))  # never two alerts (two pushes) for one change
    both = [a for a in made if len(a.score_parts["rules"]) == 2]
    assert both and all("email" in a.deliveries for a in both if a.delivery == "immediate")
