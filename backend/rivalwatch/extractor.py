"""Intelligence layer: schema-constrained extraction with evidence, validated, retried up to n times.

Before a validator rejection is spent on a retry, wrapper damage (code fences, prose, trailing commas) is repaired
locally (validator.repair_json). Latency and token usage are recorded per extraction (Extraction.meta).

Versioned prompts: PROMPTS[version] = (template, schema model, schema version). p4/s3 is the text the committed
evaluation numbers were measured on and stays byte-identical; p5/s4 adds the pricing-terms rules and the
untrusted-data rule. Cache keys include the version, so switching never reuses the other version's answers."""
import time
from dataclasses import dataclass, field

from .errors import Err
from .llm_client import LLM
from .llm_tasks import UNTRUSTED_DATA_RULE
from .schema import MAX_WATCHES, PROMPT_VERSION, S4_SCHEMA_VERSION, SCHEMA_VERSION, Profile, ProfileS4
from .validator import repair_json, validate

MAX_CHARS = 40_000

PROMPT = """You extract a competitor profile from ONE web page of a company's website.

Rules:
- Use ONLY the page text below. Never use outside knowledge. Never guess.
- If a field is not stated on this page, leave it empty (null or []). Absent is correct; inferred is wrong.
- Every item needs "evidence": an excerpt copied VERBATIM from the page text (one sentence or line)
  that directly states it.
- value_proposition: the main promise the company makes (usually the hero headline / subheadline).
- target_market: who the product is explicitly for (only if the page says so).
- features: distinct product capabilities named on the page (short names, no marketing filler).
- pricing_tiers: each plan with name, numeric price (null for "contact sales"/custom), ISO 4217 currency code
  (USD, EUR, INR, GBP, ...; null if the page shows only an ambiguous symbol such as a bare "$"),
  period ("month", "year", "one-time", "custom" or null), and the included items / limits listed for that plan.
- Optional qualifiers, ONLY when the page states them, otherwise null: pricing usage_unit (e.g. "per user"),
  pricing target_segment (who the plan is for); for value_proposition, target_market and features:
  category (short, e.g. "security"), claim (the page's own wording if it differs from value), target_persona,
  differentiator_tag ("unique", "parity" or "table_stakes" only if the page itself frames it so).
- Never copy pricing-plan contents into "features": what a plan includes goes ONLY in that plan's "included".
- Use a different evidence excerpt for each field; one sentence must not be the evidence for two different fields.
- open_roles: job openings listed on the page (title, department, location if stated).
- integrations: named third-party products it integrates with (e.g. "Slack"); customers: customer companies the
  page names or shows; compliance: certifications / attestations stated (e.g. "SOC 2 Type II", "ISO 27001", "GDPR");
  trial: free trial or free-plan terms as stated (e.g. "14-day free trial, no card required").
- self_confidence: your confidence 0-1 that the item is correct and directly supported.
{watch_rules}
Page URL: {url}
Page kind: {kind}
--- PAGE TEXT START ---
{text}
--- PAGE TEXT END ---
"""

PRICING_TERMS_RULES = """- Pricing terms for each plan, ONLY when the page states them for that plan, otherwise null:
  pricing_model: "free", "flat" (one price for the account), "per_seat" (price per user/seat), "usage" (the bill
  varies with consumption, including a base fee with an included quota plus overage) or "custom" (quote / contact sales);
  price_qualifier: "exact", "from" ("from $X", "starting at") or "up_to"; null when there is no price;
  list_price: the struck-through or pre-promotion price (an annual-vs-monthly difference is not a list price);
  promotion: the time-limited offer as stated; discount_pct: a stated percentage discount (annual billing or promotion;
  a tax rate is not a discount); min_seats: a stated minimum number of users ("up to N users" is a maximum, not a
  minimum); min_commitment: a stated minimum contract term or spend; overage: the stated rate above the included quota;
  region: ISO 3166-1 alpha-2 code (or "EU") when the page is a regional price list, else null;
  trial_days: free-trial length in days for that plan.
  price_display: the price exactly as the page shows it. terms_evidence: the verbatim excerpts that state these terms.
  Every number in a term must appear in that plan's evidence or terms_evidence. Never compute or infer a term.
"""

PROMPT_P5 = PROMPT.replace("{watch_rules}", PRICING_TERMS_RULES + "{watch_rules}").replace(
    "Page URL:", UNTRUSTED_DATA_RULE + "Page URL:")

PROMPTS: dict[str, tuple[str, type[Profile], str]] = {
    "p4": (PROMPT, Profile, SCHEMA_VERSION),
    "p5": (PROMPT_P5, ProfileS4, S4_SCHEMA_VERSION),
}

RETRY_SUFFIX = """
Your previous answer was rejected by the validator: {reason}
Return a corrected JSON object that follows the schema and the rules exactly.
"""


@dataclass
class Extraction:
    profile: Profile | None
    attempts: int
    rejections: list[str] = field(default_factory=list)  # "R2_schema: ..." per rejected attempt
    error: str | None = None  # set when extraction failed
    model_id: str = ""
    prompt_version: str = PROMPT_VERSION
    schema_version: str = SCHEMA_VERSION
    # latency_ms, prompt/output/total tokens (summed over attempts), cached_calls, repaired (local JSON repairs)
    meta: dict = field(default_factory=dict)


WATCH_RULES = """- watches: the user asked these questions about this competitor. For each one this page answers, add
  {{"question": <the question exactly as written>, "value": <short answer>, "evidence": <verbatim excerpt>}}.
  Skip questions the page does not answer; never answer from outside knowledge.
{questions}
"""


def extract(text: str, url: str, kind: str, llm: LLM, retry_limit: int = 2,
            watches: list[str] | tuple[str, ...] = (), version: str = PROMPT_VERSION) -> Extraction:
    template, model, schema_version = PROMPTS[version]
    qs = "\n".join(f"  * {q}" for q in watches[:MAX_WATCHES])
    base = template.format(url=url, kind=kind, text=text[:MAX_CHARS],
                           watch_rules=WATCH_RULES.format(questions=qs) if qs else "")
    schema = model.model_json_schema()
    prompt_version = version
    version = f"{prompt_version}/{schema_version}"
    prompt = base
    rejections: list[str] = []
    meta = {"latency_ms": 0, "prompt_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cached_calls": 0,
            "repaired": 0}
    last_usage = getattr(llm, "last_usage", None)

    def done(profile, attempts, error=None) -> Extraction:
        return Extraction(profile, attempts, rejections, error, llm.model_id, prompt_version, schema_version, meta)

    for attempt in range(1, retry_limit + 2):
        t0 = time.monotonic()
        res = llm.generate_json(prompt, schema, version)
        meta["latency_ms"] += int((time.monotonic() - t0) * 1000)
        if (u := last_usage() if last_usage else None):
            for k in ("prompt_tokens", "output_tokens", "total_tokens"):
                meta[k] += u.get(k) or 0
            meta["cached_calls"] += int(bool(u.get("cached")))
        if isinstance(res, Err):  # API failure is not a validator rejection; stop immediately
            return done(None, attempt, f"model call failed: {res.reason}")
        raw = res.value
        if (fixed := repair_json(raw)) is not None:
            raw = fixed
            meta["repaired"] += 1
        checked = validate(raw, text, watches, model)
        if not isinstance(checked, Err):
            return done(checked.value, attempt)
        rejections.append(f"{checked.kind}: {checked.reason}")
        prompt = base + RETRY_SUFFIX.format(reason=checked.reason)
    return done(None, retry_limit + 1, f"invalid after {retry_limit + 1} attempts: {rejections[-1]}")
