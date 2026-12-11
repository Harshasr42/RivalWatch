"""Intelligence layer: schema-constrained extraction with evidence, validated, retried up to n times.

Before a validator rejection is spent on a retry, wrapper damage (code fences, prose, trailing commas) is repaired
locally (validator.repair_json). Latency and token usage are recorded per extraction (Extraction.meta)."""
import time
from dataclasses import dataclass, field

from .errors import Err
from .llm_client import LLM
from .schema import MAX_WATCHES, PROMPT_VERSION, SCHEMA_VERSION, Profile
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
            watches: list[str] | tuple[str, ...] = ()) -> Extraction:
    qs = "\n".join(f"  * {q}" for q in watches[:MAX_WATCHES])
    base = PROMPT.format(url=url, kind=kind, text=text[:MAX_CHARS],
                         watch_rules=WATCH_RULES.format(questions=qs) if qs else "")
    schema = Profile.model_json_schema()
    version = f"{PROMPT_VERSION}/{SCHEMA_VERSION}"
    prompt = base
    rejections: list[str] = []
    meta = {"latency_ms": 0, "prompt_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cached_calls": 0,
            "repaired": 0}
    last_usage = getattr(llm, "last_usage", None)

    def done(profile, attempts, error=None) -> Extraction:
        return Extraction(profile, attempts, rejections, error, llm.model_id, meta=meta)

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
        checked = validate(raw, text, watches)
        if not isinstance(checked, Err):
            return done(checked.value, attempt)
        rejections.append(f"{checked.kind}: {checked.reason}")
        prompt = base + RETRY_SUFFIX.format(reason=checked.reason)
    return done(None, retry_limit + 1, f"invalid after {retry_limit + 1} attempts: {rejections[-1]}")
