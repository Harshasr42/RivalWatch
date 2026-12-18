"""Intelligence layer: validate raw model output against the schema and the page text.

Rejection rules (documented for the paper):
  R1 not valid JSON                      R2 does not match the Profile schema (types, ranges, currency)
  R3 any item with empty evidence        R4 more than half of the items have evidence that cannot be
                                            found (even approximately) in the page text -> hallucination
  R5 field-group contamination (Sprint 2, cause of the Sprint 1 0.71 draw):
     R5a pricing-plan items copied into `features`: at least 2 features (or every feature) whose value or evidence
         tokens are all contained in one plan's included item or plan evidence.
     R5b one evidence excerpt reused across different field groups (value_proposition, target_market, features,
         pricing_tiers, open_roles, ...). Identical excerpts within one group are allowed. Watch answers are exempt:
         they legitimately cite the line that also states a feature or plan.
  R6 (s4 / prompt p5) invented pricing terms: every price_display and terms_evidence excerpt must be on the page
     (verbatim, whitespace/case-normalised), and every number in a non-null term (list_price, discount_pct,
     min_seats, trial_days, and the numbers inside promotion / min_commitment / overage) must appear in that tier's
     evidence or terms_evidence. Stops the model inventing prices, discounts or seat minimums.
  Watch answers to questions that were not asked are dropped (never stored), not rejected.
Single unmatched excerpts are NOT rejected; they lower that field's confidence instead.
"""
import json
import re
from difflib import SequenceMatcher

from pydantic import ValidationError

from .errors import Err, Ok, Result
from .schema import S4_NUMERIC_TERMS, S4_TEXT_TERMS, PricingTierS4, Profile


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def excerpt_match(evidence: str, page_text: str) -> float:
    """1.0 if the excerpt appears verbatim (whitespace/case-normalized), else longest-common-run ratio."""
    ev, txt = norm(evidence), norm(page_text)
    if not ev:
        return 0.0
    if ev in txt:
        return 1.0
    m = SequenceMatcher(None, ev, txt, autojunk=False).find_longest_match(0, len(ev), 0, len(txt))
    return m.size / len(ev)


_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)
_TRAILING_COMMA = re.compile(r",\s*([}\]])")


def repair_json(raw: str) -> str | None:
    """Local, content-preserving repair of common wrapper damage (code fences, prose around the object, trailing
    commas). Returns the repaired JSON text, or None when the input is already valid or not repairable.
    Never invents content: only removes characters outside / between JSON tokens."""
    if not isinstance(raw, str):
        return None
    try:
        json.loads(raw)
        return None
    except json.JSONDecodeError:
        pass
    s = _FENCE.sub("", raw)
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        return None
    s = _TRAILING_COMMA.sub(r"\1", s[start:end + 1])
    try:
        json.loads(s)
    except json.JSONDecodeError:
        return None
    return s


def validate(raw: str, page_text: str, watches: list[str] | tuple[str, ...] = (),
             model: type[Profile] = Profile) -> Result[Profile]:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as e:
        return Err("R1_invalid_json", f"not valid JSON: {e}")
    try:
        profile = model.model_validate(data)
    except ValidationError as e:
        first = e.errors()[0]
        loc = ".".join(str(x) for x in first["loc"])
        return Err("R2_schema", f"schema violation at {loc}: {first['msg']}")
    asked = {norm(q): q for q in watches}
    profile.watches = [w.model_copy(update={"question": asked[norm(w.question)]}) for w in profile.watches
                       if norm(w.question) in asked]
    items = profile.items()
    if any(not it.evidence.strip() for _, _, it in items):
        return Err("R3_missing_evidence", "an item has empty evidence")
    if items:
        unmatched = sum(1 for _, _, it in items if excerpt_match(it.evidence, page_text) < 0.6)
        if unmatched * 2 > len(items):
            return Err("R4_hallucinated_evidence",
                       f"{unmatched}/{len(items)} evidence excerpts not found in page text")
    if (r5 := contamination(profile)) is not None:
        return r5
    if (r6 := invented_terms(profile, page_text)) is not None:
        return r6
    return Ok(profile)


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers(s: str) -> list[float]:
    """Numbers stated in a text ("$1,999.50" -> 1999.5, "14-day" -> 14)."""
    return [float(m.replace(",", "")) for m in _NUM.findall(s or "")]


def invented_terms(profile: Profile, page_text: str) -> Err | None:
    txt = norm(page_text)
    for t in profile.pricing_tiers:
        if not isinstance(t, PricingTierS4):
            continue
        quotes = [x for x in (t.price_display, *t.terms_evidence) if x]
        if (bad := next((q for q in quotes if norm(q) not in txt), None)) is not None:
            return Err("R6_invented_terms", f"tier {t.name}: excerpt \"{bad[:80]}\" is not on the page; "
                                            "price_display and terms_evidence must be copied verbatim")
        stated = numbers(" ".join([t.evidence, *quotes]))
        wanted = [(k, float(getattr(t, k))) for k in S4_NUMERIC_TERMS if getattr(t, k) is not None]
        wanted += [(k, n) for k in S4_TEXT_TERMS for n in numbers(getattr(t, k) or "")]
        if (miss := next(((k, n) for k, n in wanted if not any(abs(n - x) < 0.01 for x in stated)), None)):
            return Err("R6_invented_terms", f"tier {t.name}: {miss[0]} {miss[1]:g} is not stated in the tier's evidence "
                                            "or terms_evidence; quote the excerpt that states it, or leave it null")
    return None


def _key(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (s or "").lower()))


def contamination(profile: Profile) -> Err | None:
    plan = [set(_key(x).split()) for t in profile.pricing_tiers for x in (*t.included, t.evidence)]
    plan = [p for p in plan if p]

    def in_plan(s: str) -> bool:  # all tokens of the feature appear in one plan item ("Bank accounts" in
        toks = set(_key(s).split())  # "Unlimited Bank accounts"; tuned on ledgerly/compare, Sprint 2)
        return bool(toks) and any(toks <= p for p in plan)

    copied = [f.value for f in profile.features if in_plan(f.value) or in_plan(f.evidence)]
    if copied and (len(copied) >= 2 or len(copied) == len(profile.features)):
        return Err("R5_plan_items_in_features",
                   f"{len(copied)} pricing-plan item(s) were copied into features ({', '.join(copied[:3])}); "
                   "plan contents belong only in pricing_tiers[].included")
    groups: dict[str, set[str]] = {}
    for field, _, it in profile.items():
        if field == "watches":
            continue
        k = _key(it.evidence)
        if k:
            groups.setdefault(k, set()).add(field)
    shared = next(((k, g) for k, g in groups.items() if len(g) > 1), None)
    if shared:
        return Err("R5_evidence_reused_across_fields",
                   f"the same evidence excerpt is used for {', '.join(sorted(shared[1]))}: \"{shared[0][:80]}\"; "
                   "each field needs the excerpt that states it")
    return None
