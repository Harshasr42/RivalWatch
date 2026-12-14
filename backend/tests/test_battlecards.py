"""Feature 11: battlecards - every line cited, editable, HTML/PDF export, LLM path validated."""
import json
import re

from fastapi.testclient import TestClient

from rivalwatch.api import create_app
from rivalwatch.llm_client import FakeLLM


def _all_cited(content):
    ev = set(content["evidence"])
    lines = [ln for v in content["sections"].values() for ln in v]
    return lines and all(ln["citations"] and set(ln["citations"]) <= ev for ln in lines)


def test_template_card_edit_and_export(world):
    st, _, ids = world
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    bc = c.post(f"/companies/{ids['ledgerly']}/battlecard").json()
    assert bc["source"] == "template" and _all_cited(bc["content"])
    secs = bc["content"]["sections"]
    assert secs["pricing"] and secs["targets"] and secs["how_to_win"]
    ref = secs["pricing"][0]["citations"][0]
    bad = c.put(f"/battlecards/{bc['id']}", json={"sections": {"how_to_win": [{"text": "Trust me", "citations": ["X1"]}]}})
    assert bad.status_code == 422
    ok = c.put(f"/battlecards/{bc['id']}", json={"sections": {"how_to_win": [{"text": "Undercut Pro", "citations": [ref]}]}})
    assert ok.status_code == 200 and ok.json()["edited"] is True
    html = c.get(f"/battlecards/{bc['id']}/export", params={"format": "html"}).text
    assert "Undercut Pro" in html and "Sources" in html
    pdf = c.get(f"/battlecards/{bc['id']}/export", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_llm_card_rejects_uncited_then_accepts(world):
    st, _, ids = world
    calls = []

    def responder(prompt):
        calls.append(prompt)
        refs = re.findall(r"^\[(P\d+\.\d+)\]", prompt, re.M)
        if len(calls) == 1:
            return json.dumps({"targets": [{"text": "SMBs", "citations": ["P0.0"]}]})
        return json.dumps({"targets": [{"text": "Finance teams at SMBs", "citations": refs[:1]}],
                           "how_to_win": [{"text": "Lead with tracing", "citations": refs[-1:]}]})

    c = TestClient(create_app(st, llm=FakeLLM(responder), start_scheduler=False, use_env_llm=False))
    bc = c.post(f"/companies/{ids['ledgerly']}/battlecard").json()
    assert bc["source"] == "llm" and bc["content"]["meta"]["attempts"] == 2 and _all_cited(bc["content"])
    assert c.get(f"/companies/{ids['ledgerly']}/battlecard").json()["id"] == bc["id"]


def test_card_is_flagged_stale_when_cited_snapshot_is_superseded(world):
    from sqlalchemy import select

    from rivalwatch import store

    st, sessions, ids = world
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    cid = ids["ledgerly"]
    bc = c.post(f"/companies/{cid}/battlecard").json()
    assert bc["staleness"]["stale"] is False, bc["staleness"]
    with sessions() as s:  # a newer capture of every page replaces the snapshots the card cites
        for snap in list(s.scalars(select(store.Snapshot).join(store.Page).where(store.Page.company_id == cid,
                                                                                    store.Snapshot.profile.is_not(None)))):
            cols = {k: getattr(snap, k) for k in ("page_id", "url", "status", "text", "profile", "source_type")}
            s.add(store.Snapshot(**cols, content_hash="new-" + str(snap.id)))
        s.commit()
    got = c.get(f"/companies/{cid}/battlecard").json()
    assert got["staleness"]["stale"] and got["staleness"]["refs"]
    html = c.get(f"/battlecards/{bc['id']}/export", params={"format": "html"}).text
    assert "Outdated, rebuild recommended" in html
    assert c.get(f"/battlecards/{bc['id']}/export", params={"format": "pdf"}).status_code == 200
    rebuilt = c.post(f"/companies/{cid}/battlecard").json()
    assert rebuilt["staleness"]["stale"] is False
    assert "Outdated" not in c.get(f"/battlecards/{rebuilt['id']}/export", params={"format": "html"}).text
