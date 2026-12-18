"""Decision-support brief for one stored move (Increment C). On demand, cached on Move.brief.

The move-detection prompt and gate are untouched (tier-2 move metrics stay valid); this is a separate task.
Gate on the LLM output, line by line (failures are dropped and counted in brief['gate']):
  * observations and implications must cite the move's own evidence refs (evidence.verify_citations)
  * no unhedged claim about the competitor's intent (INTENT, applied to every text section)
  * options are options, never directives (DIRECTIVE)
Without an LLM, in the offline demo workspace, on an LLM failure or when no observation survives the gate, a
deterministic rule template is used instead: the evidence list plus standard alternatives / unknowns per move type.
"""
from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import ranking, store
from .evidence import REJECTED, Ev, change_evidence, external_evidence, merged_profile, verify_citations
from .llm_client import LLM
from .llm_tasks import UNTRUSTED_DATA_RULE, run_json_task

VERSION = "brief-p1"

# An intent claim is rejected unless the same line hedges it (may / might / could / possibly ...).
INTENT = re.compile(r"\b(intends?|intention|intent on|plans? to|planning to|wants? to|aims? to|aiming to|trying to|"
                    r"tries to|seeks? to|seeking to|strateg(?:y|ic goal) is|goal is|in order to|deliberately|"
                    r"designed to|so that they|their aim)\b", re.I)
HEDGE = re.compile(r"\b(may|might|could|possibly|perhaps|unclear|unknown|if|whether|one explanation)\b", re.I)
DIRECTIVE = re.compile(r"\b(must|have to|need to|immediately|required to)\b", re.I)


class Line(BaseModel):
    text: str = Field(min_length=5)
    citations: list[str] = Field(min_length=1, description="Evidence refs copied from the list, e.g. C12 or X3")


class Implication(Line):
    relates_to: str = Field(min_length=2, description="Which of OUR priorities or features this touches")


class Interpretation(BaseModel):
    text: str = Field(min_length=5, description="An inference, not a fact: what the evidence may mean")
    reasoning: str = Field(min_length=5)
    confidence: float = Field(ge=0, le=1)


class MoveBriefOut(BaseModel):
    observations: list[Line] = Field(min_length=1)
    interpretation: Interpretation
    alternative_explanations: list[str] = Field(min_length=1)
    implications: list[Implication] = Field(default_factory=list)
    options_to_consider: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(min_length=1)
    who_is_affected: list[str] = Field(default_factory=list)


PROMPT = """You are a competitive-intelligence analyst writing a short decision brief for {us} about one strategic
move detected at the competitor {name}: {type} ({significance}). Detection summary: {so_what}

Our company: {us}. Our target market: {market}. Features we sell: {features}.
Our alert priorities (topic weight 0-1, higher = matters more to us): {topics}. Keywords we track: {keywords}.

Rules:
- observations: only what the evidence shows, each citing the refs it relies on (copy refs exactly, e.g. "C12").
- interpretation: what the move MAY mean for the market. It is an inference: say so; never state the competitor's
  intent or plans as fact (write "may", "could", "one explanation is").
- alternative_explanations: at least one other way to read the same evidence (test, cleanup, artefact, ...).
- implications: what it may mean for {us}, each citing refs and naming in relates_to which of our priorities or
  features it touches. Skip implications that touch none of them.
- options_to_consider: options for us to weigh, phrased as options ("Consider ...", "Option: ..."); never orders.
- unknowns: at least one thing the evidence does not tell us. who_is_affected: teams on our side (Sales, Product ...).
- Use ONLY the evidence below.

""" + UNTRUSTED_DATA_RULE + """
Evidence:
{evidence}
"""

ALTERNATIVES = {
    "pricing_move": ["A time-limited promotion or price test rather than a lasting change",
                     "A packaging or display change (billing period, currency, rounding) rather than a new price",
                     "A capture artefact: compare both page versions before acting"],
    "repositioning": ["A copy refresh or homepage A/B test rather than a strategic shift",
                      "Messaging for one campaign or segment, not the whole business"],
    "product_launch": ["An existing capability newly listed on the page, not a new build",
                       "A beta or limited release that most customers cannot use yet"],
    "feature_removal": ["The feature was renamed or moved to another page", "Dropped from marketing copy only"],
    "market_expansion": ["Remote roles or a single hire, not a market entry", "Backfills for existing staff"],
    "hiring_signal": ["Backfills or seasonal hiring", "Postings kept open or reposted without active hiring"],
    "funding_event": ["Terms may differ from early reports", "New money may go to areas outside our market"],
    "leadership_event": ["A planned succession with no change in direction", "Not yet confirmed by the company"],
}
UNKNOWNS = {
    "pricing_move": ["Whether existing customers keep their old price", "How many deals the affected tiers touch"],
    "repositioning": ["Whether product and sales changed too, or only the website copy"],
    "product_launch": ["How complete the capability is and whether it is in every plan"],
    "feature_removal": ["Whether current customers lose access"],
    "market_expansion": ["Whether the roles are for sales, support or engineering in the new market"],
    "hiring_signal": ["Which teams are growing and whether postings are filled"],
    "funding_event": ["How the money will be spent"],
    "leadership_event": ["Whether the change shifts the roadmap"],
}
OPTIONS = {
    "pricing_move": ["Consider reviewing our price on the overlapping tiers",
                     "Consider giving sales a talking point for open deals against {name}"],
    "repositioning": ["Consider checking whether the new message targets our customers"],
    "product_launch": ["Consider comparing the capability with ours before the next roadmap review"],
    "feature_removal": ["Consider whether the gap is an opening for our sales team"],
    "market_expansion": ["Consider watching {name} in that market for the next few runs"],
    "hiring_signal": ["Consider watching which roles fill over the next runs"],
    "funding_event": ["Consider preparing for faster product or pricing moves from {name}"],
    "leadership_event": ["Consider watching for direction changes after the transition"],
}
AFFECTED = {"pricing": ["Sales", "Pricing / finance"], "product": ["Product", "Sales"],
            "positioning": ["Marketing", "Sales"], "hiring": ["Leadership"], "expansion": ["Sales", "Leadership"],
            "funding_leadership": ["Leadership"]}
LEAD = {"pricing_move": "a pricing change", "repositioning": "a change in positioning", "product_launch": "a new capability",
        "feature_removal": "a removed capability", "market_expansion": "a move into a new market",
        "hiring_signal": "a hiring push", "funding_event": "a funding event", "leadership_event": "a leadership change"}


def move_pool(s: Session, m: store.Move) -> list[Ev]:
    """The move's own evidence, as current evidence-pool items (refs rejected since detection drop out)."""
    want = {(e.kind, e.ref_id) for e in s.scalars(select(store.MoveEvidence).where(store.MoveEvidence.move_id == m.id))}
    pool = change_evidence(s, m.company_id) + external_evidence(s, m.company_id)
    return [e for e in pool if (e.kind, e.ref_id) in want]


def _baseline(s: Session) -> tuple[str, dict, list[str]]:
    base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).first()
    prof = merged_profile(s, base.id) if base else {"features": [], "target_market": None}
    return (base.name if base else "us"), prof, ranking.baseline_terms(s)


def _bad_text(t: str, directive: bool = False) -> str | None:
    if INTENT.search(t) and not HEDGE.search(t):
        return "intent claim"
    if directive and DIRECTIVE.search(t):
        return "directive"
    return None


def gate(out: MoveBriefOut, pool: dict[str, Ev]) -> tuple[dict, dict]:
    """Apply the brief gate. Returns (sections, report); report counts every dropped line and why."""
    report: dict = {"dropped": [], "kept": 0, "citations": 0, "valid_citations": 0}

    def drop(sec: str, text: str, why: str) -> None:
        report["dropped"].append({"section": sec, "text": text[:120], "reason": why})

    def cited(sec: str, lines: list) -> list[dict]:
        kept = []
        for ln in lines:
            v = verify_citations(ln.citations, pool)
            report["citations"] += len(set(ln.citations))
            report["valid_citations"] += len(v.valid)
            why = "no valid citation: " + "; ".join(v.reasons) if v.status == REJECTED else _bad_text(ln.text)
            if why:
                drop(sec, ln.text, why)
                continue
            kept.append({**ln.model_dump(), "citations": v.valid, "verification": v.status})
        return kept

    def plain(sec: str, items: list[str], directive: bool = False) -> list[str]:
        kept = []
        for t in items:
            if why := _bad_text(t, directive):
                drop(sec, t, why)
            else:
                kept.append(t)
        return kept

    interp = out.interpretation.model_dump()
    if why := _bad_text(out.interpretation.text) or _bad_text(out.interpretation.reasoning):
        drop("interpretation", out.interpretation.text, why)
        interp = None
    sec = {"observations": cited("observations", out.observations), "interpretation": interp,
           "alternative_explanations": plain("alternative_explanations", out.alternative_explanations),
           "implications": cited("implications", out.implications),
           "options_to_consider": plain("options_to_consider", out.options_to_consider, directive=True),
           "unknowns": plain("unknowns", out.unknowns), "who_is_affected": out.who_is_affected}
    report["kept"] = sum(len(v) for k, v in sec.items() if isinstance(v, list) and k != "who_is_affected")
    return sec, report


def rule_brief(m: store.Move, pool: list[Ev], name: str, us: str, prio: dict, terms: list[str]) -> dict:
    pd = {e.ref: e for e in pool}
    obs = [{"text": e.text, "citations": [e.ref], "verification": verify_citations([e.ref], pd).status} for e in pool]
    refs = [e.ref for e in pool]
    topic = ranking.MOVE_TOPIC.get(m.type, "product")
    weight = prio["topics"].get(topic, 0.5)
    impl = [{"text": f"This touches our {topic.replace('_', ' / ')} priority (weight {weight:.1f}).",
             "citations": refs, "relates_to": topic, "verification": verify_citations(refs, pd).status}
            ] if refs and weight >= 0.5 else []
    for e in pool:
        hits = [t for t in terms if t in e.text.lower()]
        if hits:
            impl.append({"text": f"It mentions {', '.join(hits[:3])}, which {us} also sells.", "citations": [e.ref],
                         "relates_to": "our features", "verification": obs[pool.index(e)]["verification"]})
    return {"observations": obs,
            "interpretation": {"text": f"Inference: the evidence may point to {LEAD.get(m.type, m.type)} at {name}.",
                               "reasoning": f"Rule template for {m.type}: {len(pool)} piece(s) of evidence passed "
                                            "the move gate. Read the observations before acting.",
                               "confidence": m.confidence or 0.0},
            "alternative_explanations": ALTERNATIVES.get(m.type, ["The evidence may be incomplete"]),
            "implications": impl,
            "options_to_consider": [o.format(name=name) for o in OPTIONS.get(m.type, [])],
            "unknowns": UNKNOWNS.get(m.type, ["What else changed that we did not capture"]),
            "who_is_affected": AFFECTED.get(topic, ["Leadership"])}


def build(s: Session, m: store.Move, llm: LLM | None) -> dict:
    """Generate (not cache) the brief for move m. Never raises for LLM problems: falls back to the rule template."""
    pool = move_pool(s, m)
    name = s.get(store.Company, m.company_id).name
    us, prof, terms = _baseline(s)
    prio = ranking.priorities(s)
    pd = {e.ref: e for e in pool}
    meta: dict = {"evidence_items": len(pool)}
    sections, report, source = None, None, "rules"
    if llm is not None and pool:
        tm = prof.get("target_market") or {}
        prompt = PROMPT.format(
            us=us, name=name, type=m.type, significance=m.significance, so_what=m.so_what,
            market=tm.get("value") or "unknown", keywords=", ".join(prio["keywords"]) or "none",
            features=", ".join(f["value"] for f in prof["features"][:40]) or "unknown",
            topics=", ".join(f"{k} {v}" for k, v in prio["topics"].items()),
            evidence="\n".join(e.line() for e in pool))

        def check(v: MoveBriefOut) -> str | None:
            bad = sorted({r for ln in [*v.observations, *v.implications] for r in ln.citations if r not in pd})
            return f"unknown evidence refs {bad}; cite only refs from the list" if bad else None

        res = run_json_task(llm, prompt, MoveBriefOut, VERSION, check=check)
        meta |= {"attempts": res.attempts, "rejections": res.rejections, "error": res.error, "model_id": llm.model_id}
        if res.value is not None:
            sections, report = gate(res.value, pd)
            if sections["observations"]:
                source = "llm+gate"
            else:
                meta["fallback"] = "no observation passed the gate; rule template used"
        else:
            meta["fallback"] = f"LLM failed ({res.error}); rule template used"
    elif llm is None:
        meta["setup_hint"] = "Rule template (no LLM in this workspace)."
    if source == "rules":
        sections = rule_brief(m, pool, name, us, prio, terms)
    return {**sections, "source": source, "version": VERSION, "gate": report, "meta": meta,
            "evidence": {e.ref: e.public() for e in pool}, "generated_at": datetime.now().astimezone().isoformat()}


def get_brief(s: Session, m: store.Move, llm: LLM | None, refresh: bool = False) -> dict:
    """Cached on Move.brief. A rules brief made without trying an LLM is regenerated once one is available
    (a brief whose LLM call failed is not retried on every view: that needs refresh)."""
    b = m.brief
    stale = b and b.get("source") == "rules" and "attempts" not in (b.get("meta") or {}) and llm is not None
    if b and not refresh and not stale and b.get("version") == VERSION:
        return b
    m.brief = build(s, m, llm)
    s.commit()
    return m.brief
