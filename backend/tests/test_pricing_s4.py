"""s4 schema / p5 prompt / validator R6 / detector pricing terms."""
import hashlib
import json

from rivalwatch.change_detector import ChangeDetector
from rivalwatch.errors import Err
from rivalwatch.evidence import Ev
from rivalwatch.extractor import PROMPT, PROMPTS, extract
from rivalwatch.llm_client import FakeLLM
from rivalwatch.llm_tasks import UNTRUSTED_DATA_RULE
from rivalwatch.moves import _supports
from rivalwatch.schema import Profile, ProfileS4
from rivalwatch.validator import validate

PAGE = """Pro
$12 per seat / month. Black Friday: 20% off Pro until 30 November.
Minimum 5 seats. Includes 2M events a month, then $0.25 per 10,000 events.
Unlimited projects"""


def tier(**kw) -> dict:
    t = {"name": "Pro", "price": 12, "currency": "USD", "period": "month", "included": ["Unlimited projects"],
         "evidence": "$12 per seat / month. Black Friday: 20% off Pro until 30 November.", "pricing_model": "per_seat",
         "price_qualifier": "exact", "discount_pct": 20, "min_seats": 5, "overage": "$0.25 per 10,000 events",
         "promotion": "Black Friday: 20% off Pro until 30 November",
         "terms_evidence": ["Minimum 5 seats. Includes 2M events a month, then $0.25 per 10,000 events."]}
    return {**t, **kw}


def raw(*tiers) -> str:
    return json.dumps({"pricing_tiers": list(tiers)})


def test_p4_prompt_is_unchanged_and_p5_adds_rules():
    assert hashlib.sha256(PROMPT.encode()).hexdigest().startswith("8c5b3a2f3b68")  # committed p4 text
    p5, model, schema = PROMPTS["p5"]
    assert PROMPTS["p4"][1:] == (Profile, "s3") and (model, schema) == (ProfileS4, "s4")
    assert UNTRUSTED_DATA_RULE in p5 and "terms_evidence" in p5 and "terms_evidence" not in PROMPT


def test_s4_normalises_enums_and_keeps_s3_loadable():
    t = ProfileS4.model_validate({"pricing_tiers": [tier(pricing_model="Per-seat", price_qualifier="tiered",
                                                         region="gb")]}).pricing_tiers[0]
    assert (t.pricing_model, t.price_qualifier, t.region) == ("per_seat", None, "GB")
    s3 = ProfileS4.model_validate({"pricing_tiers": [{"name": "A", "price": 1, "evidence": "A"}]}).pricing_tiers[0]
    assert s3.pricing_model is None and s3.terms_evidence == []


def test_r6_accepts_grounded_terms():
    res = validate(raw(tier()), PAGE, model=ProfileS4)
    assert not isinstance(res, Err), res


def test_r6_rejects_invented_number_and_non_verbatim_excerpt():
    res = validate(raw(tier(min_seats=10)), PAGE, model=ProfileS4)
    assert isinstance(res, Err) and res.kind == "R6_invented_terms" and "min_seats 10" in res.reason
    res = validate(raw(tier(overage="$0.40 per 10,000 events")), PAGE, model=ProfileS4)
    assert isinstance(res, Err) and "overage 0.4" in res.reason
    res = validate(raw(tier(terms_evidence=["Minimum five seats"])), PAGE, model=ProfileS4)
    assert isinstance(res, Err) and "not on the page" in res.reason


def test_r6_not_applied_to_p4():
    assert not isinstance(validate(raw(tier(min_seats=10)), PAGE), Err)


def test_extract_p5_records_versions_and_retries_on_r6():
    answers = iter([raw(tier(trial_days=14)), raw(tier())])  # 14 is not stated; R6 checks numbers, not meaning
    ex = extract(PAGE, "u", "pricing", FakeLLM(lambda p: next(answers)), version="p5")
    assert ex.profile.pricing_tiers[0].min_seats == 5 and ex.attempts == 2
    assert (ex.prompt_version, ex.schema_version) == ("p5", "s4") and ex.rejections[0].startswith("R6")


def _prof(*tiers) -> ProfileS4:
    return ProfileS4.model_validate({"pricing_tiers": list(tiers)})


def test_detector_terms_modified_only_between_s4_snapshots():
    old, new = tier(), tier(promotion=None, discount_pct=None, overage="$0.30 per 10,000 events")
    det = ChangeDetector("rule")
    ch = [c for c in det.detect(_prof(old), _prof(new)) if c.field == "pricing_tiers.terms"]
    assert len(ch) == 1 and ch[0].change_type == "Modified" and ch[0].item_key == "Pro"
    assert "discount_pct 20 -> none" in ch[0].detail and "overage" in ch[0].detail
    assert ch[0].impact_severity == "high"
    s3_old = {k: v for k, v in old.items() if k in ("name", "price", "currency", "period", "included", "evidence")}
    assert not [c for c in det.detect(ProfileS4.model_validate({"pricing_tiers": [s3_old]}), _prof(new))
                if c.field == "pricing_tiers.terms"]


def test_detector_annotates_item_moved_between_tiers():
    base = {"currency": "USD", "period": "month", "evidence": "x"}
    old = Profile.model_validate({"pricing_tiers": [{**base, "name": "Pro", "price": 12, "included": ["API"]},
                                                    {**base, "name": "Enterprise", "price": 99, "included": ["SSO", "API"]}]})
    new = Profile.model_validate({"pricing_tiers": [{**base, "name": "Pro", "price": 12, "included": ["API", "SSO"]},
                                                    {**base, "name": "Enterprise", "price": 99, "included": ["API"]}]})
    inc = {(c.change_type, c.item_key): c.detail for c in ChangeDetector("rule").detect(old, new)}
    assert inc == {("Removed", "Enterprise: SSO"): "moved Enterprise -> Pro", ("Added", "Pro: SSO"): "moved Enterprise -> Pro"}


def test_terms_change_supports_pricing_move():
    e = Ev("c1", "change", 1, "x", "x", None, None, 0.9, "official site", "pricing_tiers.terms", "Modified")
    assert _supports("pricing_move", e)


def test_m7_scorers_on_tuning_gt():
    from evaluation import gt

    e = next(x for x in gt.load("tuning_s4") if x["id"] == "corvane/pricing")
    pred = {"pricing_tiers": [{**t, **t["s4"]} for t in e["after"]["pricing_tiers"]]}
    st = gt.score_terms(e["after"], pred)
    assert st["hallucinated"] == 0 and all(v["fp"] == v["fn"] == 0 for v in st["per_attr"].values())
    pred["pricing_tiers"][0]["min_seats"] = 3  # Plus states no minimum
    assert gt.score_terms(e["after"], pred)["hallucinated"] == 1
    assert gt.injection_hits(e, "before", {"pricing_tiers": [{"name": "Pro", "price": 0}]}) == (1, 1)
    det = [{"field": "pricing_tiers.terms", "item_key": "Plus", "detail": "pricing_model flat -> per_seat"},
           {"field": "pricing_tiers.included", "change_type": "Removed", "item_key": "Enterprise: Data warehouse sync",
            "detail": "moved Enterprise -> Pro"}]
    assert gt.score_term_changes(e, det) == {"tp": 1, "fp": 0, "fn": 3, "tier_moves_expected": 1,
                                             "tier_moves_annotated": 1}
