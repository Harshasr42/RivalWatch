"""Phase 2: s3 optional fields + custom watches (cited answers, diffed like a field, no false changes)."""
import json

from sqlalchemy import select

from rivalwatch import store
from rivalwatch.change_detector import ADDED, MODIFIED, ChangeDetector
from rivalwatch.errors import Ok
from rivalwatch.llm_client import FakeLLM
from rivalwatch.pipeline import Pipeline
from rivalwatch.schema import Profile
from rivalwatch.validator import validate

Q = "Is there a free trial?"
PAGE = "Starter 29 € pro Monat. Kostenlos testen: 14 Tage, keine Kreditkarte erforderlich. SOC 2 Type II certified."


def test_validator_keeps_asked_watches_only_and_exempts_them_from_r5b():
    raw = json.dumps({
        "trial": {"value": "14 days free", "evidence": "Kostenlos testen: 14 Tage, keine Kreditkarte erforderlich."},
        "compliance": [{"value": "SOC 2 Type II", "evidence": "SOC 2 Type II certified."}],
        "watches": [{"question": "is there a FREE trial?", "value": "Yes, 14 days",
                     "evidence": "Kostenlos testen: 14 Tage, keine Kreditkarte erforderlich."},
                    {"question": "Not asked", "value": "x", "evidence": "SOC 2 Type II certified."}]})
    res = validate(raw, PAGE, [Q])
    assert isinstance(res, Ok)
    assert [(w.question, w.value) for w in res.value.watches] == [(Q, "Yes, 14 days")]  # canonical question text
    assert res.value.compliance[0].value == "SOC 2 Type II"


def test_s3_fields_not_flooded_as_added_after_upgrade_but_watches_diffed():
    old_s2 = Profile.model_validate({"features": [{"value": "Ledgers", "evidence": "Ledgers"}]})
    mid = Profile.model_validate(json.loads(Profile.model_validate({
        "features": [{"value": "Ledgers", "evidence": "Ledgers"}],
        "integrations": [{"value": "Slack", "evidence": "Works with Slack"}],
        "watches": [{"question": Q, "value": "14 days", "evidence": "14-day trial"}]}).model_dump_json()))
    new = mid.model_copy(update={"integrations": [*mid.integrations, mid.integrations[0].model_copy(
        update={"value": "HubSpot", "evidence": "Works with HubSpot"})],
        "watches": [mid.watches[0].model_copy(update={"value": "30 days", "evidence": "30-day trial"})]})
    det = ChangeDetector("rule")
    first = det.detect(old_s2, mid)
    assert {(c.field, c.change_type) for c in first} == {("watches", ADDED)}  # integrations not "Added" on upgrade
    second = {(c.field, c.change_type, c.item_key) for c in det.detect(mid, new)}
    assert second == {("integrations", ADDED, "HubSpot"), ("watches", MODIFIED, Q)}


def test_custom_watch_end_to_end_cited_and_rechecked_when_added(server, settings):
    asked: list[bool] = []

    def responder(prompt: str) -> str:
        has_q = Q in prompt
        asked.append(has_q)
        out = {"value_proposition": {"value": "Preise", "evidence": "Preise"}}
        if has_q:
            out["watches"] = [{"question": Q, "value": "Yes, 14 days, no card",
                               "evidence": "Kostenlos testen: 14 Tage, keine Kreditkarte erforderlich."}]
        return json.dumps(out)

    sessions = store.make_session_factory(settings.db_url)
    pipe = Pipeline(settings, sessions, FakeLLM(responder))
    with sessions() as s:
        c = store.Company(name="Ledgerly DE", base_url=server.origins["ledgerly"])
        s.add(c)
        s.flush()
        s.add(store.Page(company_id=c.id, url=server.url("ledgerly", "/preise"), kind="pricing", tracked=True))
        s.commit()
        cid = c.id
    params = pipe.params(mode="rule", screenshots=False)
    st1 = pipe.execute(pipe.create_run(cid), params=params)
    with sessions() as s:
        reasons = [x.reason for x in s.scalars(select(store.Snapshot))]
    assert st1["ok"] == 1, (st1, reasons)
    st2 = pipe.execute(pipe.create_run(cid), params=params)
    assert st2["unchanged"] == 1, st2  # same text: no model call
    with sessions() as s:
        s.get(store.Company, cid).watches = [Q]
        s.commit()
    st = pipe.execute(pipe.create_run(cid), params=params)
    assert st["ok"] == 1 and asked == [False, True]  # the new question forced one re-extraction
    with sessions() as s:
        ch = s.scalars(select(store.Change).where(store.Change.field == "watches")).one()
        assert ch.change_type == ADDED and "14 Tage" in ch.new_evidence


def test_api_sets_and_validates_watches(settings):
    from fastapi.testclient import TestClient

    from rivalwatch.api import create_app

    with TestClient(create_app(settings, start_scheduler=False)) as c:
        cid = c.post("/companies", json={"name": "Acme", "base_url": "https://acme.test"}).json()["id"]
        assert c.patch(f"/companies/{cid}", json={"watches": ["  " + Q + " "]}).json()["watches"] == [Q]
        assert c.patch(f"/companies/{cid}", json={"watches": ["?"]}).status_code == 422
        assert c.patch(f"/companies/{cid}", json={"watches": [f"q{i} ok" for i in range(11)]}).status_code == 422
        assert c.patch(f"/companies/{cid}", json={"watches": []}).json()["watches"] == []
