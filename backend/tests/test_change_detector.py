from rivalwatch.change_detector import ADDED, MODIFIED, NO_CHANGE, REMOVED, REWORDED, ChangeDetector
from rivalwatch.errors import Err, Ok
from rivalwatch.schema import Profile


def P(**kw) -> Profile:
    return Profile.model_validate(kw)


def ev(v, e=None):
    return {"value": v, "evidence": e or v}


def tier(name, price, inc=()):
    return {"name": name, "price": price, "currency": "USD", "period": "month", "included": list(inc), "evidence": name}


def types(changes):
    return sorted((c.field, c.change_type, c.item_key) for c in changes)


def test_price_change_shows_old_new_and_percent():
    [c] = ChangeDetector("rule").detect(P(pricing_tiers=[tier("Pro", 29)]), P(pricing_tiers=[tier("Pro", 35)]))
    assert c.change_type == MODIFIED and c.price_old == 29 and c.price_new == 35 and c.price_pct == 20.7
    assert "29 -> 35" in c.detail


def test_added_removed_tiers_and_features():
    old = P(features=[ev("SSO"), ev("Audit log")], pricing_tiers=[tier("Free", 0)])
    new = P(features=[ev("SSO"), ev("AI meeting notes")], pricing_tiers=[tier("Free", 0), tier("Scale", 79)])
    got = types(ChangeDetector("rule").detect(old, new))
    assert ("features", ADDED, "AI meeting notes") in got
    assert ("features", REMOVED, "Audit log") in got
    assert ("pricing_tiers", ADDED, "Scale") in got


def test_ordering_only_is_no_meaningful_change():
    old = P(pricing_tiers=[tier("Free", 0), tier("Plus", 8)], features=[ev("A thing"), ev("B thing")])
    new = P(pricing_tiers=[tier("Plus", 8), tier("Free", 0)], features=[ev("B thing"), ev("A thing")])
    [c] = ChangeDetector("rule").detect(old, new)
    assert c.change_type == NO_CHANGE


def test_same_evidence_different_value_wording_is_not_a_change():
    old = P(features=[ev("Log search", "Log search")])
    new = P(features=[ev("Searching logs", "Log search")])
    assert ChangeDetector("rule").detect(old, new)[0].change_type == NO_CHANGE


def fake_embed(vectors):
    def embed(texts):
        return Ok([vectors.get(t, [0.0, 0.0, 1.0]) for t in texts])
    return embed


def test_hybrid_reworded_vs_rule_modified():
    old = P(value_proposition=ev("Close your books in days, not weeks."))
    new = P(value_proposition=ev("Close your books in days instead of weeks."))
    vec = {"Close your books in days, not weeks.": [1, 0, 0], "Close your books in days instead of weeks.": [0.97, 0.24, 0]}
    [r] = ChangeDetector("rule").detect(old, new)
    [h] = ChangeDetector("hybrid", fake_embed(vec), 0.9, 0.7).detect(old, new)
    assert r.change_type == MODIFIED
    assert h.change_type == REWORDED and h.similarity >= 0.9


def test_hybrid_low_similarity_stays_modified_and_unpaired_becomes_add_remove():
    vec = {"Observability": [1, 0, 0], "AI incident response": [0.75, 0.66, 0], "Service maps": [1, 0, 0],
           "Payroll": [0, 1, 0]}
    det = ChangeDetector("hybrid", fake_embed(vec), 0.9, 0.7)
    [vp] = det.detect(P(value_proposition=ev("Observability")), P(value_proposition=ev("AI incident response")))
    assert vp.change_type == MODIFIED
    got = types(det.detect(P(features=[ev("Service maps")]), P(features=[ev("Payroll")])))
    assert got == [("features", ADDED, "Payroll"), ("features", REMOVED, "Service maps")]


def test_semantic_failure_degrades_to_rule_and_is_recorded():
    det = ChangeDetector("hybrid", lambda t: Err("llm_error", "429"), 0.9, 0.7)
    [c] = det.detect(P(value_proposition=ev("a b c")), P(value_proposition=ev("a b d")))
    assert c.change_type == MODIFIED and det.mode == "rule" and "429" in det.semantic_error


def test_included_items_diffed_per_tier():
    old = P(pricing_tiers=[tier("Team", 49, ["Slack alerts"])])
    new = P(pricing_tiers=[tier("Team", 49, ["Slack alerts", "AI root-cause analysis"])])
    [c] = ChangeDetector("rule").detect(old, new)
    assert (c.field, c.change_type, c.item_key) == ("pricing_tiers.included", ADDED, "Team: AI root-cause analysis")


def test_items_quoting_one_sentence_are_one_added_change():
    old = P(features=[ev("Dashboards", "Dashboards for every team.")])
    sentence = "Shop apparel, accessories, footwear and bags in one place."
    new = P(features=[ev("Dashboards", "Dashboards for every team."),
                      ev("apparel", sentence), ev("accessories", sentence),
                      ev("footwear", sentence), ev("bags", sentence)])
    [c] = ChangeDetector("rule").detect(old, new)
    assert (c.change_type, c.item_key, c.new_value) == (ADDED, "apparel, accessories, footwear, bags", "apparel, accessories, footwear, bags")
    assert c.new_evidence == sentence


def test_open_roles_from_one_sentence_stay_separate():
    line = "We are hiring Engineer and Designer."
    old = P()
    new = P(open_roles=[{"title": "Engineer", "evidence": line}, {"title": "Designer", "evidence": line}])
    changes = ChangeDetector("rule").detect(old, new)
    assert len(changes) == 2 and all(c.change_type == ADDED for c in changes)
