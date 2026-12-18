"""Feature 17 - competitor discovery from my company's profile. The LLM suggests candidates (name, homepage, reason);
each is verified politely (robots.txt, one homepage fetch) and scored by profile similarity to my company.
Nothing is monitored until a human approves the suggestion."""
from __future__ import annotations

from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import netguard, store
from .api_util import Ctx, ctx_of, db, get_or_404, row
from .change_detector import cosine, jaccard
from .cleaner import clean
from .collector import RobotsPolicy
from .config import Settings
from .errors import Err
from .evidence import merged_profile
from .llm_client import LLM
from .llm_tasks import UNTRUSTED_DATA_RULE, run_json_task

VERSION = "discover-p2"  # p2: untrusted-data rule
# Never suggested as a "competitor homepage": aggregators / sites whose terms forbid scraping (PROJECT_BRIEF).
BLOCKED = ("google.", "linkedin.com", "g2.com", "glassdoor.", "crunchbase.com", "capterra.com", "facebook.com",
           "twitter.com", "x.com", "wikipedia.org")


class Candidate(BaseModel):
    name: str = Field(min_length=1)
    homepage: str = Field(description="official homepage URL, https://...")
    reason: str = Field(min_length=10, description="why it competes, tied to the profile below")


class CandidatesOut(BaseModel):
    candidates: list[Candidate] = Field(default_factory=list, max_length=10)


PROMPT = """Our company's public website profile is below. Suggest up to {n} DIRECT competitors: companies whose
product would be evaluated in the same deal by the same buyer. For each give the company name, its official
homepage URL and a one-sentence reason that refers to specific items of our profile (target market, features,
pricing). Only companies you are confident exist. Do not include us ({name}) or {exclude}.

""" + UNTRUSTED_DATA_RULE + """
Our profile:
{profile}
"""


def profile_text(p: dict) -> str:
    lines = [f"Value proposition: {p['value_proposition']['value']}" if p["value_proposition"] else "",
             f"Target market: {p['target_market']['value']}" if p["target_market"] else "",
             "Features: " + "; ".join(f["value"] for f in p["features"][:25]),
             "Plans: " + "; ".join(f"{t['name']} {t.get('price')}" for t in p["pricing_tiers"])]
    return "\n".join(x for x in lines if x)


def verify(url: str, base_text: str, settings: Settings, llm: LLM | None, robots: RobotsPolicy) -> dict:
    host = urlsplit(url).netloc.lower()
    if urlsplit(url).scheme not in ("http", "https") or not host:
        return {"ok": False, "reason": "not an http(s) URL"}
    if any(b in host for b in BLOCKED):
        return {"ok": False, "reason": "aggregator / blocked domain, not a company homepage"}
    if not robots.allowed(url):
        return {"ok": False, "reason": "robots.txt disallows fetching the homepage"}
    try:
        r = netguard.get(url, timeout=min(settings.timeout, 15), follow_redirects=True,
                      headers={"User-Agent": settings.user_agent})
    except httpx.HTTPError as e:
        return {"ok": False, "reason": f"unreachable: {type(e).__name__}"}
    if r.status_code >= 400:
        return {"ok": False, "reason": f"HTTP {r.status_code}"}
    page = clean(r.text)
    text = page.text[:3000]
    sim, method = round(jaccard(base_text, text), 4), "jaccard"
    if llm is not None and text:
        res = llm.embed([base_text, text])
        if not isinstance(res, Err):
            sim, method = round(cosine(*res.value), 4), "embedding"
    return {"ok": True, "final_url": str(r.url), "title": page.title, "similarity": sim, "method": method}


def suggest(s: Session, llm: LLM | None, settings: Settings, online: bool, n: int = 6) -> dict:
    base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).first()
    if base is None:
        return {"available": False, "hint": "Mark one company as 'my company' first."}
    if llm is None:
        return {"available": False, "hint": "Competitor discovery needs GEMINI_API_KEY (the LLM proposes candidates)."}
    if not online:
        return {"available": False, "hint": "Discovery fetches candidate homepages; switch to the Real workspace."}
    prof = merged_profile(s, base.id)
    if not prof["sources"]:
        return {"available": False, "hint": f"Run monitoring on {base.name} first: no extracted profile yet."}
    known = [c.base_url for c in s.scalars(select(store.Company))]
    btxt = profile_text(prof)
    res = run_json_task(llm, PROMPT.format(n=n, name=base.name, exclude=", ".join(known) or "-", profile=btxt),
                        CandidatesOut, VERSION)
    if res.value is None:
        return {"available": True, "error": res.error, "suggestions": []}
    robots = RobotsPolicy(settings.user_agent, min(settings.timeout, 15))
    known_hosts = {urlsplit(u).netloc.lower().removeprefix("www.") for u in known}
    out = []
    for c in res.value.candidates:
        u = urlsplit(c.homepage)
        if u.scheme not in ("http", "https") or not u.netloc:  # e.g. "https5://x": not a website, never a suggestion
            continue
        if urlsplit(c.homepage).netloc.lower().removeprefix("www.") in known_hosts:
            continue
        if s.scalars(select(store.CompetitorSuggestion).where(store.CompetitorSuggestion.url == c.homepage)).first():
            continue
        v = verify(c.homepage, btxt, settings, llm, robots)
        sug = store.CompetitorSuggestion(name=c.name, url=c.homepage, reason=c.reason, similarity=v.get("similarity"),
                                         verification=v, status="suggested" if v["ok"] else "dismissed",
                                         model_id=llm.model_id)
        s.add(sug)
        s.flush()
        out.append(row(sug))
    s.commit()
    return {"available": True, "suggestions": sorted(out, key=lambda x: -(x["similarity"] or 0))}


router = APIRouter(tags=["discovery"])


class Decision(BaseModel):
    action: Literal["approve", "dismiss"]


@router.post("/competitors/discover")
def discover_route(s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    return suggest(s, ctx.llm, ctx.settings, ctx.online)


@router.get("/competitors/suggestions")
def list_route(status: str | None = None, s: Session = Depends(db)):
    q = select(store.CompetitorSuggestion).order_by(store.CompetitorSuggestion.similarity.desc().nullslast())
    if status:
        q = q.where(store.CompetitorSuggestion.status == status)
    return [row(x) for x in s.scalars(q)]


def decide(s: Session, sid: int, action: Literal["approve", "dismiss"]) -> store.CompetitorSuggestion:
    """Approve creates the competitor company; page discovery and tracking are done by the API layer (api.py)."""
    sug = get_or_404(s, store.CompetitorSuggestion, sid)
    if action == "dismiss":
        sug.status = "dismissed"
    else:
        if sug.status == "approved":
            raise HTTPException(409, "already approved")
        url = sug.verification.get("final_url") or sug.url
        host = urlsplit(url).netloc.lower().removeprefix("www.")
        twin = next((x for x in s.scalars(select(store.Company))
                     if urlsplit(x.base_url).netloc.lower().removeprefix("www.") == host), None)
        if twin:
            raise HTTPException(409, f"{twin.name} is already tracked ({host})")
        c = store.Company(name=sug.name, base_url=url.rstrip("/"), schedule="weekly")  # same default as Add company
        s.add(c)
        s.flush()
        sug.status, sug.company_id = "approved", c.id
    s.commit()
    return sug
