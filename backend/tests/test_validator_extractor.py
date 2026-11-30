import json

from evaluation.evaluate import validator_suite

from rivalwatch.errors import Err, Ok
from rivalwatch.extractor import extract
from rivalwatch.llm_client import FakeLLM
from rivalwatch.validator import excerpt_match, validate

TEXT = "Pricing\nPro\n$29 / month\nEmail support"


def test_valid_profile_passes():
    raw = json.dumps({"pricing_tiers": [{"name": "Pro", "price": 29, "currency": "usd", "period": "month",
                                         "included": ["Email support"], "evidence": "$29 / month"}]})
    res = validate(raw, TEXT)
    assert isinstance(res, Ok)
    assert res.value.pricing_tiers[0].currency == "USD"


def test_absent_fields_stay_empty():
    res = validate("{}", TEXT)
    assert isinstance(res, Ok)
    assert res.value.value_proposition is None and res.value.features == []


def test_rejections_have_reason_codes():
    assert validate("{bad", TEXT).kind == "R1_invalid_json"
    assert validate(json.dumps({"features": "x"}), TEXT).kind == "R2_schema"
    hallucinated = json.dumps({"features": [{"value": "AI", "evidence": "Totally invented sentence here"}]})
    assert validate(hallucinated, TEXT).kind == "R4_hallucinated_evidence"


def test_excerpt_match_exact_and_partial():
    assert excerpt_match("email   SUPPORT", TEXT) == 1.0
    assert 0 < excerpt_match("Email supporting staff", TEXT) < 1


def test_validator_suite_rejects_all_malformed_and_accepts_valid():
    r = validator_suite()
    assert r["malformed_rejected"] == r["malformed_cases"]
    assert r["valid_falsely_rejected"] == 0


def test_extract_retries_then_succeeds():
    outputs = iter(["not json", json.dumps({"features": [{"value": "Email support", "evidence": "Email support"}]})])
    ex = extract(TEXT, "http://x", "pricing", FakeLLM(lambda p: next(outputs)), retry_limit=2)
    assert ex.profile is not None and ex.attempts == 2 and len(ex.rejections) == 1


def test_extract_gives_up_after_retry_limit():
    llm = FakeLLM(lambda p: "nope")
    ex = extract(TEXT, "http://x", "pricing", llm, retry_limit=2)
    assert ex.profile is None and ex.attempts == 3 and llm.stats["api_calls"] == 3
    assert "invalid after 3 attempts" in ex.error


def test_retry_prompt_contains_validator_feedback():
    prompts = []

    def responder(p):
        prompts.append(p)
        return "{bad"

    extract(TEXT, "http://x", "pricing", FakeLLM(responder), retry_limit=1)
    assert "rejected by the validator" in prompts[1]


def test_api_error_is_not_retried_as_validation():
    class Broken(FakeLLM):
        def generate_json(self, *a):
            return Err("llm_error", "quota")

    ex = extract(TEXT, "http://x", "pricing", Broken(lambda p: ""), retry_limit=2)
    assert ex.profile is None and ex.attempts == 1 and "quota" in ex.error
