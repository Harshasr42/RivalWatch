"""Feature 16 (Ask RivalWatch) and feature 17 (competitor discovery)."""
import json
import re

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from rivalwatch import ask, competitor_discovery, store
from rivalwatch.api import create_app
from rivalwatch.llm_client import FakeLLM


def test_keyword_mode_without_key(world):
    st, sessions, ids = world
    with sessions() as s:
        r = ask.reindex(s, None)
        assert r["added"] > 10 and r["embedded"] == 0
        assert ask.reindex(s, None)["added"] == 0  # incremental
        hit = ask.ask(s, None, "How much does Ledgerly Pro cost per month?")
        assert hit["retrieval"] == "keyword" and hit["answer"] is None and hit["setup_hint"]
        assert any("Pro" in c["text"] for c in hit["citations"]) and all(c["date"] for c in hit["citations"])
        miss = ask.ask(s, None, "Who won the 1998 football world cup?")
        assert miss["answer"] == ask.NO_EVIDENCE and miss["citations"] == []


def test_reindex_drops_evidence_of_deleted_companies(world):
    st, sessions, ids = world
    with sessions() as s:
        ask.reindex(s, None)
        s.delete(s.get(store.Company, ids["ledgerly"]))
        s.commit()
        r = ask.reindex(s, None)
        assert r["removed"] > 0
        left = s.scalars(select(store.EvidenceChunk.company_id)).all()
        assert ids["ledgerly"] not in left


def test_reindex_dedupes_duplicate_profile_items(world):
    """A profile listing the same plan twice yields one key twice; the batch insert must not hit UNIQUE(key)."""
    _, sessions, _ = world
    with sessions() as s:
        snap = next(x for x in s.scalars(select(store.Snapshot).where(store.Snapshot.status == "ok"))
                    if (x.profile or {}).get("pricing_tiers"))
        tiers = snap.profile["pricing_tiers"]
        snap.profile = {**snap.profile, "pricing_tiers": [*tiers, tiers[0]]}
        s.commit()
        first = ask.reindex(s, None)
        keys = list(s.scalars(select(store.EvidenceChunk.key)))
        assert first["added"] == len(keys) == len(set(keys))
        assert ask.reindex(s, None)["added"] == 0


def test_ask_falls_back_when_index_sync_fails(world, monkeypatch):
    st, sessions, _ = world
    with sessions() as s:
        ask.reindex(s, None)

    def broken(*_a):
        raise OperationalError("INSERT INTO evidence_index", {}, Exception("database is locked"))

    monkeypatch.setattr(ask, "reindex", broken)
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    r = c.post("/ask", json={"question": "How much does Ledgerly Pro cost per month?"})
    assert r.status_code == 200
    body = r.json()
    assert body["retrieval"] == "keyword" and body["citations"] and "OperationalError" in body["index_error"]


def test_grounded_answer_with_validated_citations(world, monkeypatch):
    st, sessions, _ = world
    monkeypatch.setattr(ask, "MIN_SIMILARITY", 0.05)  # hash-embedding test double: low cosine scale
    calls = []

    def responder(prompt):
        calls.append(prompt)
        ids = re.findall(r"^\[(K\d+)\]", prompt, re.M)
        if len(calls) == 1:
            return json.dumps({"answer": "USD 35", "citations": ["K999999"]})
        return json.dumps({"answer": "Ledgerly Pro costs USD 35 per month.", "citations": ids[:2]})

    c = TestClient(create_app(st, llm=FakeLLM(responder), start_scheduler=False, use_env_llm=False))
    r = c.post("/ask", json={"question": "Ledgerly Pro plan price per month"}).json()
    assert r["grounded"] and r["retrieval"] == "embedding" and len(calls) == 2
    assert r["citations"] and all(x["id"].startswith("K") and x["url"] for x in r["citations"])


def test_refuses_when_model_finds_no_evidence(world, monkeypatch):
    st, sessions, _ = world
    monkeypatch.setattr(ask, "MIN_SIMILARITY", 0.05)
    llm = FakeLLM(lambda p: json.dumps({"answer": "x", "citations": [], "insufficient_evidence": True}))
    with sessions() as s:
        ask.reindex(s, llm)
        r = ask.ask(s, llm, "What is Ledgerly's office address?")
    assert r["answer"] == ask.NO_EVIDENCE and not r["grounded"]


def test_discovery_needs_baseline_key_and_network(world, server):
    st, sessions, ids = world
    with sessions() as s:
        assert "GEMINI_API_KEY" in competitor_discovery.suggest(s, None, st, True)["hint"]
        llm = FakeLLM(lambda p: json.dumps({"candidates": [
            {"name": "Quillbase", "homepage": server.origins["quillbase"] + "/", "reason": "Knowledge base for teams"
                                                                               " that overlaps our search features."},
            {"name": "SomeCo", "homepage": "https://www.linkedin.com/company/someco", "reason": "Profile page on a "
                                                                                             "social network."}]}))
        assert "Real workspace" in competitor_discovery.suggest(s, llm, st, False)["hint"]
        r = competitor_discovery.suggest(s, llm, st, True)
        by = {x["name"]: x for x in r["suggestions"]}
        assert by["Quillbase"]["status"] == "suggested" and by["Quillbase"]["similarity"] is not None
        assert by["SomeCo"]["status"] == "dismissed" and "blocked" in by["SomeCo"]["verification"]["reason"]
        assert competitor_discovery.suggest(s, llm, st, True)["suggestions"] == []  # no duplicates
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    r = c.post(f"/competitors/suggestions/{by['Quillbase']['id']}", json={"action": "approve"}).json()
    assert r["status"] == "approved" and r["company_id"]
    with sessions() as s:
        assert s.get(store.Company, r["company_id"]).name == "Quillbase"
        assert not s.scalars(select(store.Page).where(store.Page.company_id == r["company_id"])).all()  # not monitored yet


def test_ask_always_gets_the_workspace_competitor_cards(world):
    st, sessions, ids = world
    seen = []

    def answer(prompt: str) -> str:
        seen.append(prompt)
        return json.dumps({"answer": "x", "citations": [], "insufficient_evidence": True})

    llm = FakeLLM(answer)
    with sessions() as s:
        s.add(store.CompetitorSuggestion(name="Quillbase", url="https://quillbase.example/", reason="Knowledge base",
                                         verification={"ok": True}))
        s.commit()
        ask.reindex(s, llm)
        ask.ask(s, llm, "which potential competitors do we have")
    assert "Quillbase is a suggested competitor (status suggested)" in seen[-1]
    assert "schedule" in seen[-1] and "pages tracked" in seen[-1]  # company summary cards are in the prompt too


def test_ask_failures_become_safe_responses(world, monkeypatch):
    st, _, _ = world
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False), raise_server_exceptions=False)

    def locked(*_a, **_k):
        raise OperationalError("SELECT", {}, Exception("database is locked"))

    monkeypatch.setattr(ask, "retrieve", locked)
    r = c.post("/ask", json={"question": "What does Ledgerly charge for Pro?"})
    assert r.status_code == 503 and "busy" in r.json()["detail"]

    def boom(*_a, **_k):
        raise KeyError("secret internals")

    monkeypatch.setattr(ask, "retrieve", boom)
    r = c.post("/ask", json={"question": "What does Ledgerly charge for Pro?"})
    assert r.status_code == 500 and "KeyError" in r.json()["detail"] and "secret" not in r.json()["detail"]


def test_ask_greeting_is_not_insufficient_evidence(world):
    st, _, _ = world
    body = TestClient(create_app(st, start_scheduler=False, use_env_llm=False)).post("/ask", json={"question": "hello"}).json()
    assert body["retrieval"] == "none" and body["insufficient_evidence"] is False and body["citations"] == []


def test_suggestion_with_malformed_url_is_never_created(world):
    st, sessions, _ = world
    llm = FakeLLM(lambda p: json.dumps({"candidates": [
        {"name": "Hugo", "homepage": "https5://hugo.example", "reason": "Looks like a competitor of our scheduling."}]}))
    with sessions() as s:
        r = competitor_discovery.suggest(s, llm, st, True)
        assert r["suggestions"] == [] and not list(s.scalars(select(store.CompetitorSuggestion)))
