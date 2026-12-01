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
