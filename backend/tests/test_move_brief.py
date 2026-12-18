"""Increment C: decision briefs - gate (uncited / intent / directive lines dropped), rule fallback, cache, API."""
import json
import re
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import select

from rivalwatch import move_brief, moves, store
from rivalwatch.api import create_app
from rivalwatch.evidence import Ev
from rivalwatch.llm_client import FakeLLM
from rivalwatch.move_brief import MoveBriefOut


def _pricing_move(s, cid):
    moves.detect(s, None, cid)
    return s.scalars(select(store.Move).where(store.Move.company_id == cid, store.Move.type == "pricing_move")).one()


def _answer(refs, observation="Pro plan price rose from 29 to 35."):
    return json.dumps({
        "observations": [{"text": observation, "citations": refs[:1]},
                         {"text": "Ledgerly intends to push small teams onto annual plans.", "citations": refs[:1]}],
        "interpretation": {"text": "This may be a move up-market.", "reasoning": "Price rose on the mid tier.",
                           "confidence": 0.6},
        "alternative_explanations": ["A temporary price test."],
        "implications": [{"text": "Our Pro tier now undercuts theirs.", "citations": refs[:1], "relates_to": "pricing"}],
        "options_to_consider": ["Consider a sales talking point on price.", "We must cut our price immediately."],
        "unknowns": ["Whether existing customers keep the old price."],
        "who_is_affected": ["Sales"]})


def _refs(prompt):
    return re.findall(r"^\[([CX]\d+)\]", prompt, re.M)


def test_gate_drops_uncited_intent_and_directive_lines():
    ts = datetime(2026, 1, 1, tzinfo=UTC)
    pool = {"C1": Ev("C1", "change", 1, "pricing", "x", None, ts, 1.0, "official site", "pricing_tiers", "Modified")}
    out = MoveBriefOut.model_validate({
        "observations": [{"text": "Price rose on Pro.", "citations": ["C1"]},
                         {"text": "Price rose on Team.", "citations": ["C404"]},  # unknown ref
                         {"text": "They plan to exit the SMB market.", "citations": ["C1"]},  # unhedged intent
                         {"text": "They may be trying to move up-market.", "citations": ["C1"]}],  # hedged: kept
        "interpretation": {"text": "Their strategy is to squeeze SMBs.", "reasoning": "price", "confidence": 0.5},
        "alternative_explanations": ["A price test."],
        "options_to_consider": ["Consider matching on Pro.", "You must respond immediately."],
        "unknowns": ["Whether old customers are affected."]})
    sec, rep = move_brief.gate(out, pool)
    assert [o["text"] for o in sec["observations"]] == ["Price rose on Pro.", "They may be trying to move up-market."]
    assert sec["observations"][0]["verification"] == "verified"
    assert sec["interpretation"] is None and sec["options_to_consider"] == ["Consider matching on Pro."]
    reasons = sorted(d["reason"].split(":")[0] for d in rep["dropped"])
    assert reasons == ["directive", "intent claim", "intent claim", "no valid citation"]
    assert rep["citations"] == 4 and rep["valid_citations"] == 3


def test_rule_brief_without_llm(world):
    _, sessions, ids = world
    with sessions() as s:
        m = _pricing_move(s, ids["ledgerly"])
        b = move_brief.get_brief(s, m, None)
        assert b["source"] == "rules" and b["meta"]["setup_hint"]
        assert b["observations"] and all(set(o["citations"]) <= set(b["evidence"]) for o in b["observations"])
        assert b["alternative_explanations"] and b["unknowns"] and b["options_to_consider"]
        assert b["implications"][0]["relates_to"] == "pricing"  # pricing weight 1.0 in default priorities
        assert s.get(store.Move, m.id).brief["version"] == move_brief.VERSION  # cached


def test_llm_brief_is_gated_and_cached(world):
    _, sessions, ids = world
    calls = []
    llm = FakeLLM(lambda p: (calls.append(p), _answer(_refs(p)))[1])
    with sessions() as s:
        m = _pricing_move(s, ids["ledgerly"])
        b = move_brief.get_brief(s, m, llm)
        assert b["source"] == "llm+gate" and "untrusted third-party content" in calls[0]
        assert [o["text"] for o in b["observations"]] == ["Pro plan price rose from 29 to 35."]
        assert {d["reason"] for d in b["gate"]["dropped"]} == {"intent claim", "directive"}
        assert b["implications"][0]["relates_to"] == "pricing"
        assert move_brief.get_brief(s, m, llm) == b and len(calls) == 1  # served from the cache
        move_brief.get_brief(s, m, llm, refresh=True)
        assert len(calls) == 2


def test_no_surviving_observation_falls_back_to_rules(world):
    _, sessions, ids = world
    llm = FakeLLM(lambda p: _answer(_refs(p), observation="They want to kill the free tier."))
    with sessions() as s:
        b = move_brief.get_brief(s, _pricing_move(s, ids["ledgerly"]), llm)
    assert b["source"] == "rules" and "no observation passed" in b["meta"]["fallback"]
    assert b["meta"]["attempts"] == 1  # LLM was tried: a later view does not call it again


def test_brief_api(world):
    st, sessions, ids = world
    with sessions() as s:
        mid = _pricing_move(s, ids["ledgerly"]).id
        hidden = store.Move(company_id=ids["ledgerly"], type="funding_event", significance="high", so_what="x",
                            source="llm+gate", gate_passed=False, gate={})
        s.add(hidden)
        s.commit()
        hid = hidden.id
    llm = FakeLLM(lambda p: _answer(_refs(p)))
    c = TestClient(create_app(st, llm=llm, start_scheduler=False, use_env_llm=False))
    assert c.get("/moves", params={"company_id": ids["ledgerly"]}).json()[0]["has_brief"] is False
    b = c.get(f"/moves/{mid}/brief").json()
    assert b["source"] == "llm+gate" and b["evidence"]
    assert c.post(f"/moves/{mid}/brief").json()["source"] == "llm+gate" and llm.stats["api_calls"] == 2
    assert c.get(f"/moves/{hid}/brief").status_code == 409
    assert c.get("/moves/999999/brief").status_code == 404
