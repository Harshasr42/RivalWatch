"""Feature 10: positioning vs my company."""
from fastapi.testclient import TestClient

from rivalwatch.api import create_app
from rivalwatch.positioning import Matcher, monthly


def test_matcher_and_monthly():
    m = Matcher()
    assert m.score("SSO", "sso") == (1.0, "exact")
    assert m.score("Log search", "Lightning-fast log search")[1] == "jaccard"
    assert m.best("Payroll", ["Audit trail", "Log search"])[0] is None
    assert monthly({"price": 120, "period": "year"}) == 10 and monthly({"price": None}) is None


def test_positioning_api(world):
    st, _, ids = world
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    r = c.get("/positioning").json()
    assert r["available"] and r["baseline_id"] == ids["stackpulse"] and r["setup_hint"]
    lid = str(ids["ledgerly"])
    assert r["feature_matrix"] and all("baseline" in row["cells"] for row in r["feature_matrix"])
    assert r["they_have_you_dont"][lid] and all(x["evidence"] for x in r["they_have_you_dont"][lid])
    assert r["only_you"] and all(x["evidence"] for x in r["only_you"])
    names = {x["company_name"] for x in r["pricing_ladder"]}
    assert {"Ledgerly", "Stackpulse"} <= names
    prices = [x["monthly_price"] for x in r["pricing_ladder"] if x["monthly_price"] is not None]
    assert prices == sorted(prices)
    assert lid in r["target_market_overlap"]


def test_positioning_without_baseline(world):
    st, sessions, ids = world
    from rivalwatch import store

    with sessions() as s:
        s.get(store.Company, ids["stackpulse"]).is_baseline = False
        s.commit()
    r = TestClient(create_app(st, start_scheduler=False, use_env_llm=False)).get("/positioning").json()
    assert r["available"] is False and "baseline" in r["hint"]


def test_monthly_rate_stated_in_evidence_is_not_divided_again():
    billed_yearly = {"price": 12, "period": "year", "evidence": "Teams ($12/user/month billed yearly, $16 monthly)"}
    assert monthly(billed_yearly) == 12  # the page states a monthly rate; "year" is only the billing term
    assert monthly({"price": 120, "period": "year", "evidence": "$120 per year"}) == 10
    assert monthly({"price": 120, "period": "year"}) == 10
