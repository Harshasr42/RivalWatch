"""Intelligence layer: schema-constrained extraction with evidence, validated, retried up to n times."""
from dataclasses import dataclass, field

from .errors import Err
from .llm_client import LLM
from .schema import PROMPT_VERSION, SCHEMA_VERSION, Profile
from .validator import validate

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
- pricing_tiers: each plan with name, numeric price (null for "contact sales"/custom), ISO currency,
  period ("month", "year", "one-time" or null), and the included items listed for that plan.
- Never copy pricing-plan contents into "features": what a plan includes goes ONLY in that plan's "included".
- Use a different evidence excerpt for each field; one sentence must not be the evidence for two different fields.
- open_roles: job openings listed on the page (title, department, location if stated).
- self_confidence: your confidence 0-1 that the item is correct and directly supported.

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


def extract(text: str, url: str, kind: str, llm: LLM, retry_limit: int = 2) -> Extraction:
    base = PROMPT.format(url=url, kind=kind, text=text[:MAX_CHARS])
    schema = Profile.model_json_schema()
    version = f"{PROMPT_VERSION}/{SCHEMA_VERSION}"
    prompt = base
    rejections: list[str] = []
    for attempt in range(1, retry_limit + 2):
        res = llm.generate_json(prompt, schema, version)
        if isinstance(res, Err):  # API failure is not a validator rejection; stop immediately
            return Extraction(None, attempt, rejections, f"model call failed: {res.reason}", llm.model_id)
        checked = validate(res.value, text)
        if not isinstance(checked, Err):
            return Extraction(checked.value, attempt, rejections, None, llm.model_id)
        rejections.append(f"{checked.kind}: {checked.reason}")
        prompt = base + RETRY_SUFFIX.format(reason=checked.reason)
    return Extraction(None, retry_limit + 1, rejections,
                      f"invalid after {retry_limit + 1} attempts: {rejections[-1]}", llm.model_id)
