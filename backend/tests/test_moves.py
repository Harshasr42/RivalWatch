"""Feature 9: strategic moves - rule engine (no key), LLM proposal + gate, idempotence, API."""
import json
import re

from fastapi.testclient import TestClient
from sqlalchemy import select

from rivalwatch import moves, store
from rivalwatch.api import create_app
from rivalwatch.llm_client import FakeLLM


def test_rule_moves_without_llm(world):
    st, sessions, ids = world
    with sessions() as s:
        out = moves.detect(s, None, ids["ledgerly"])
        assert out["source"] == "rules" and out["meta"]["setup_hint"]
        got = {m.type: m for m in s.scalars(select(store.Move).where(store.Move.company_id == ids["ledgerly"]))}
    assert {"pricing_move", "product_launch", "hiring_signal", "repositioning"} <= set(got)
    assert all(m.gate_passed for m in got.values())
    assert got["pricing_move"].significance == "medium"  # Pro +20.7% and a new tier, below the 25% "high" bar
    assert got["hiring_signal"].gate["checks"]["min_two_new_roles"]


def test_detect_is_idempotent(world):
    _, sessions, ids = world
    with sessions() as s:
        first = moves.detect(s, None, ids["ledgerly"])["created"]
        again = moves.detect(s, None, ids["ledgerly"])["created"]
    assert first and again == []


def _llm_proposing(calls):
    def responder(prompt):
        calls.append(prompt)
        refs = re.findall(r"^\[(C\d+)\] .*pricing_tiers Modified", prompt, re.M)
        roles = re.findall(r"^\[(C\d+)\] .*open_roles Added", prompt, re.M)
        if len(calls) == 1:  # first answer cites an unknown ref -> must be rejected and retried
            return json.dumps({"moves": [{"type": "pricing_move", "significance": "high", "so_what": "Price up",
                                          "evidence": ["C99999"], "self_confidence": 0.9}]})
        return json.dumps({"moves": [
            {"type": "pricing_move", "significance": "high", "so_what": "Pro got 20% pricier.",
             "evidence": refs[:1], "self_confidence": 0.9},
            {"type": "funding_event", "significance": "high", "so_what": "They raised money.",  # unsupported
             "evidence": roles[:1], "self_confidence": 0.8}]})
    return responder


def test_llm_moves_are_gated(world):
    _, sessions, ids = world
    calls = []
    with sessions() as s:
        out = moves.detect(s, FakeLLM(_llm_proposing(calls)), ids["ledgerly"])
        assert out["source"] == "llm+gate" and out["meta"]["attempts"] == 2
        assert "unknown evidence refs" in out["meta"]["rejections"][0]
        assert len(out["created"]) == 1 and out["hidden"] == 1
        hidden = s.scalars(select(store.Move).where(store.Move.gate_passed.is_(False))).one()
        assert hidden.type == "funding_event" and not hidden.gate["checks"]["type_supported"]
        shown = s.get(store.Move, out["created"][0])
        assert shown.type == "pricing_move" and shown.confidence > 0
        ev = s.scalars(select(store.MoveEvidence).where(store.MoveEvidence.move_id == shown.id)).all()
        assert ev and ev[0].excerpt and ev[0].url


def test_moves_api_hides_weak_moves_and_reviews(world):
    st, _, ids = world
    app = create_app(st, llm=FakeLLM(_llm_proposing([])), start_scheduler=False, use_env_llm=False)
    c = TestClient(app)
    r = c.post(f"/companies/{ids['ledgerly']}/moves/detect").json()
    assert len(r["created"]) == 1
    shown = c.get("/moves", params={"company_id": ids["ledgerly"]}).json()
    assert [m["type"] for m in shown] == ["pricing_move"] and shown[0]["evidence"]
    assert len(c.get("/moves", params={"include_hidden": True}).json()) == 2
    assert c.post(f"/moves/{shown[0]['id']}/review", json={"action": "confirm"}).json()["review_status"] == "confirmed"
