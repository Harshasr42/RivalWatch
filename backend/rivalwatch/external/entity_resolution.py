"""Entity resolution: is this external item about OUR monitored company?

Additive evidence score in [0, 1] (rules documented for the paper, constants set on the tuning/dev mocks):
  ER-a official domain: item URL / publisher on the company domain, or the source's own entity website (Wikidata P856,
       GitHub org blog) equals the domain                                                         +0.60
       ... the source names a DIFFERENT official website for this entity                           -0.60
  ER-b name: compact name as a whole word in the title +0.50, only in the body +0.25; split variant ("Tally Forge")
       +0.20; known alias +0.40
  ER-c distinctive name (coined, >= 7 letters, not a common word)                                  +0.20
  ER-d news verb right after the name ("X raises", "X appoints")                                   +0.15
  ER-e another entity type right after the name ("X Games", "X Logistics", "X marina")             -0.25
  ER-f context: item shares profile keywords (industry/product)            >= 2 hits +0.30, 1 hit +0.15
Decision: >= 0.75 matched; 0.45-0.75 possible ("possible match - confirm?", shown for human review only);
< 0.45 discarded. A common-word or short name without domain or context evidence is capped at 'possible'.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .base import CompanyCtx, RawItem
from .reliability import host

MATCHED, POSSIBLE = 0.75, 0.45
SUFFIXES = r"\b(inc|inc\.|ltd|llc|gmbh|bv|b\.v\.|labs|hq|technologies|technology|software|ai|io|app|co|corp|group)\b"
NEWS_VERBS = set("raises raised lands secures appoints appointed names hires launches launched introduces unveils "
                 "expands opens acquires acquired announces partners releases rolls adds debuts enters files "
                 "cuts lays is was has".split())
ENTITY_TYPES = set("games ironworks foundry logistics marina hotel hotels restaurant records studios studio farms farm "
                   "construction realty motors foods pharmacy church school fc band brewery winery shipping freight "
                   "fire department county state "
                   "dental clinic salon apparel boutique cafe park festival theatre theater museum".split())
COMMON = set("linear notion stripe square slack zoom box plaid mercury ramp brex loom monday asana front close "
             "pilot rippling gusto deel figma frame base bolt apollo".split())
STOP = set("the a an and or of for to in on at by with from is are be our your their its as it this that new more "
           "all any can you we they".split())


def compact(name: str) -> str:
    n = re.sub(SUFFIXES, " ", name.lower())
    return re.sub(r"[^a-z0-9]+", "", n)


def words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


@dataclass
class Resolution:
    status: str  # matched | possible | discarded
    score: float
    reasons: list[str]


def _is_domain(h: str, domain: str | None) -> bool:
    return bool(domain) and bool(h) and (h == domain or h.endswith("." + domain))


def resolve(item: RawItem, c: CompanyCtx) -> Resolution:
    sc, why = 0.0, []
    domain = (c.domain or "").lower().removeprefix("www.") or None
    cname = compact(c.name)
    # ER-a
    if _is_domain(host(item.url), domain) or _is_domain(host(item.publisher_url), domain):
        sc += 0.60
        why.append("ER-a item is on the official domain")
    elif item.entity_url:
        if _is_domain(host(item.entity_url), domain):
            sc += 0.60
            why.append(f"ER-a {item.source} lists the official website {host(item.entity_url)}")
        elif domain:
            sc -= 0.60
            why.append(f"ER-a {item.source} lists a different website ({host(item.entity_url)})")
    elif domain and domain in f"{item.title} {item.summary or ''}".lower():
        sc += 0.40
        why.append("ER-a text mentions the official domain")
    # ER-b..e on the title (and body)
    tw, bw = words(item.title), words(item.summary or "")
    hit_idx = next((i for i, w in enumerate(tw) if w == cname), None)
    split = None
    if hit_idx is None:
        for i in range(len(tw) - 1):
            if tw[i] + tw[i + 1] == cname:
                split = i
                break
    alias = next((a for a in c.aliases if compact(a) and compact(a) != cname and
                  re.search(rf"\b{re.escape(a.lower())}\b", item.title.lower())), None)
    after = None
    if hit_idx is not None:
        sc += 0.50
        why.append("ER-b exact name in title")
        after = tw[hit_idx + 1] if hit_idx + 1 < len(tw) else None
    elif split is not None:
        sc += 0.20
        why.append("ER-b split name variant in title (ambiguous)")
        after = tw[split + 2] if split + 2 < len(tw) else None
    elif alias:
        sc += 0.40
        why.append(f"ER-b alias '{alias}' in title")
    elif cname in bw:
        sc += 0.25
        why.append("ER-b name only in body")
    distinctive = len(cname) >= 7 and cname not in COMMON
    if distinctive and (hit_idx is not None or cname in bw):
        sc += 0.20
        why.append("ER-c distinctive name")
    if after in NEWS_VERBS:
        sc += 0.15
        why.append(f"ER-d news verb after name ('{after}')")
    if after in ENTITY_TYPES:
        sc -= 0.25
        why.append(f"ER-e name is part of another entity ('... {after}')")
    # ER-f
    ctx_terms = {w for k in c.context for w in words(k) if w not in STOP and len(w) > 2}
    text_terms = set(tw) | set(bw)
    hits = sorted(ctx_terms & text_terms)
    if len(hits) >= 2:
        sc += 0.30
        why.append(f"ER-f context {hits[:4]}")
    elif hits:
        sc += 0.15
        why.append(f"ER-f context {hits}")
    sc = round(max(0.0, min(1.0, sc)), 3)
    status = "matched" if sc >= MATCHED else "possible" if sc >= POSSIBLE else "discarded"
    has_hard = any(r.startswith("ER-a item") or r.startswith("ER-a") and "lists the official" in r for r in why)
    if status == "matched" and (cname in COMMON or len(cname) <= 4) and not has_hard and not hits:
        status = "possible"
        why.append("common-word name without domain or context evidence -> needs confirmation")
    return Resolution(status, sc, why)
