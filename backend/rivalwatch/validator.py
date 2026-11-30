"""Intelligence layer: validate raw model output against the schema and the page text.

Rejection rules (documented for the paper):
  R1 not valid JSON                      R2 does not match the Profile schema (types, ranges, currency)
  R3 any item with empty evidence        R4 more than half of the items have evidence that cannot be
                                            found (even approximately) in the page text -> hallucination
Single unmatched excerpts are NOT rejected; they lower that field's confidence instead.
"""
import json
import re
from difflib import SequenceMatcher

from pydantic import ValidationError

from .errors import Err, Ok, Result
from .schema import Profile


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


def validate(raw: str, page_text: str) -> Result[Profile]:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as e:
        return Err("R1_invalid_json", f"not valid JSON: {e}")
    try:
        profile = Profile.model_validate(data)
    except ValidationError as e:
        first = e.errors()[0]
        loc = ".".join(str(x) for x in first["loc"])
        return Err("R2_schema", f"schema violation at {loc}: {first['msg']}")
    items = profile.items()
    if any(not it.evidence.strip() for _, _, it in items):
        return Err("R3_missing_evidence", "an item has empty evidence")
    if items:
        unmatched = sum(1 for _, _, it in items if excerpt_match(it.evidence, page_text) < 0.6)
        if unmatched * 2 > len(items):
            return Err("R4_hallucinated_evidence",
                       f"{unmatched}/{len(items)} evidence excerpts not found in page text")
    return Ok(profile)
