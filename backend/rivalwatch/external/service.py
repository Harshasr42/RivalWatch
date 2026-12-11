"""External-intelligence service: run every available connector for one company, resolve entities, score
reliability, classify events, deduplicate stories, persist items + facts + coverage. Never raises; every connector
problem becomes a coverage row (needs_key / capped / unavailable / error). Also serves Company 360 + the timeline."""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import alerts, store
from ..api_util import Ctx, ctx_of, db, get_or_404, row
from ..change_detector import MEANINGFUL
from ..errors import Err
from ..evidence import merged_profile
from .base import CompanyCtx, Http, MockHttp, RawItem
from .connectors import ALL
from .dedupe import Story, canonical, cluster
from .entity_resolution import resolve
from .grounding import Grounding
from .reliability import host, score
from .signals import event_type, sentiment

FACT_KEYS = ("founded", "hq", "founders", "employees", "industry", "parent", "website", "github_org",
             "github_public_repos", "github_stars_top10")


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def company_ctx(s: Session, c: store.Company) -> CompanyCtx:
    prof = merged_profile(s, c.id)
    ctx = [x["value"] for x in (prof["target_market"], prof["value_proposition"]) if x]
    ctx += [f["value"] for f in prof["features"][:15]]
    return CompanyCtx(c.id, c.name, (c.domain or host(c.base_url) or None), list(c.aliases or []), ctx)


def connectors_for(s: Session):
    return [Grounding(s), *ALL]


def refresh(s: Session, c: store.Company, http: Http, ctx: Ctx | None = None,
            company: CompanyCtx | None = None) -> dict:
    cc = company or company_ctx(s, c)
    settings = http.settings or (ctx.settings if ctx else None)
    mock = isinstance(http, MockHttp)
    fetched: list[RawItem] = []
    coverage = []
    for con in connectors_for(s):
        ok, hint = con.available(settings) if settings else (True, None)
        if mock:  # recorded responses (evaluation / demo): a connector is "on" iff something was recorded for it
            recorded = any(http.root.glob(f"{con.name}*"))
            if not recorded:
                coverage.append((con.name, "offline" if ok else "needs_key", hint or "no recorded response", 0))
                continue
        elif not ok:
            coverage.append((con.name, "needs_key", hint, 0))
            continue
        res = con.fetch(cc, http)
        if isinstance(res, Err):
            st = "capped" if res.kind == "capped" else ("offline" if mock else res.kind)
            coverage.append((con.name, st, res.reason, 0))
            continue
        fetched += res.value
        coverage.append((con.name, "ok", hint, len(res.value)))
    new_ids: list[int] = []
    for it in fetched:
        r = resolve(it, cc)
        tier, rel = score(it.source, it.url, it.publisher_url, cc.domain)
        ev = it.raw.get("event_type") or (event_type(it.title, it.summary) if it.kind in ("news", "social") else
                                          "launch" if it.kind == "release" else None)
        x = s.scalars(select(store.ExternalItem).where(store.ExternalItem.company_id == c.id,
                                                       store.ExternalItem.source == it.source,
                                                       store.ExternalItem.url == it.url)).first()
        fields = dict(kind=it.kind, canonical_url=canonical(it.url), title=it.title, summary=it.summary,
                      publisher=it.publisher, published_at=it.published_at, event_type=ev,
                      sentiment=sentiment(it.title, it.summary) if it.kind in ("news", "social") else None,
                      reliability=rel, reliability_tier=tier, resolution_score=r.score, resolution_reasons=r.reasons,
                      raw={**it.raw, "native_id": it.native_id, "facts": it.facts, "entity_url": it.entity_url,
                           "publisher_url": it.publisher_url})
        if x is None:
            x = store.ExternalItem(company_id=c.id, source=it.source, url=it.url, resolution=r.status, **fields)
            s.add(x)
            s.flush()
            new_ids.append(x.id)
        else:
            for k, v in fields.items():
                setattr(x, k, v)
            if x.review_status == "pending":  # a human decision is never overwritten
                x.resolution = r.status
        if it.kind == "fact" and x.resolution == "matched":
            for k, vals in it.facts.items():
                if k in FACT_KEYS and vals:
                    f = s.scalars(select(store.CompanyFact).where(store.CompanyFact.company_id == c.id,
                                                                  store.CompanyFact.key == k,
                                                                  store.CompanyFact.source == it.source)).first()
                    val = ", ".join(vals)
                    if f is None:
                        s.add(store.CompanyFact(company_id=c.id, key=k, value=val, source=it.source, source_url=it.url))
                    else:
                        f.value, f.source_url, f.fetched_at = val, it.url, store.now()
    s.flush()
    _dedupe(s, c)
    for name, st, detail, n in coverage:
        cv = s.scalars(select(store.Coverage).where(store.Coverage.company_id == c.id,
                                                    store.Coverage.source == name)).first()
        if cv is None:
            s.add(store.Coverage(company_id=c.id, source=name, status=st, detail=detail, items=n))
        else:
            cv.status, cv.detail, cv.items, cv.checked_at = st, detail, n, store.now()
    s.commit()
    counts = {k: len(list(s.scalars(select(store.ExternalItem.id).where(store.ExternalItem.company_id == c.id,
                                                                       store.ExternalItem.resolution == k))))
              for k in ("matched", "possible", "discarded")}
    out = {"company_id": c.id, "new_items": new_ids, "resolution": counts, "http": http.stats,
           "coverage": [{"source": n, "status": st, "detail": d, "items": k} for n, st, d, k in coverage]}
    if ctx is not None:
        out["alerts"] = alerts.on_external(s, ctx, new_ids)
    return out


def _dedupe(s: Session, c: store.Company) -> None:
    items = list(s.scalars(select(store.ExternalItem).where(store.ExternalItem.company_id == c.id,
                                                            store.ExternalItem.kind.in_(["news", "social"]),
                                                            store.ExternalItem.resolution.in_(["matched", "possible"]))))
    stories = [Story(x.id, x.url, x.title, x.event_type, x.published_at, x.reliability, x.source) for x in items]
    groups = cluster(stories, c.name)
    by_id = {x.id: x for x in items}
    members: dict[str, list[store.ExternalItem]] = {}
    for xid, (cid, primary, _) in groups.items():
        by_id[xid].cluster_id, by_id[xid].is_primary = cid, primary
        members.setdefault(cid, []).append(by_id[xid])
    for xs in members.values():
        for x in xs:
            x.also_reported_by = [{"source": o.source, "publisher": o.publisher, "url": o.url}
                                  for o in xs if o.id != x.id] if x.is_primary else []


# ---- Company 360 + timeline ----------------------------------------------------------------------------------------
def company_360(s: Session, cid: int) -> dict:
    c = get_or_404(s, store.Company, cid)
    items = list(s.scalars(select(store.ExternalItem).where(store.ExternalItem.company_id == cid)
                           .order_by(store.ExternalItem.published_at.desc().nullslast())))
    shown = [x for x in items if x.resolution == "matched" and x.is_primary and x.review_status != "rejected"]
    facts: dict[str, list] = {}
    for f in s.scalars(select(store.CompanyFact).where(store.CompanyFact.company_id == cid)):
        facts.setdefault(f.key, []).append({"value": f.value, "source": f.source, "url": f.source_url,
                                            "fetched_at": f.fetched_at.isoformat()})

    def brief(x):
        return {k: v for k, v in row(x).items() if k not in ("raw", "resolution_reasons")}

    news = [brief(x) for x in shown if x.kind in ("news", "social")]
    cutoff = datetime.now(UTC) - timedelta(days=90)
    recent = [x for x in shown if x.kind in ("news", "social") and x.sentiment is not None and
              (x.published_at is None or x.published_at.replace(tzinfo=x.published_at.tzinfo or UTC) >= cutoff)]
    cov = [row(v) for v in s.scalars(select(store.Coverage).where(store.Coverage.company_id == cid)
                                     .order_by(store.Coverage.source))]
    return {
        "company": row(c),
        "facts": facts,
        "news_timeline": news,
        "events": [brief(x) for x in shown if x.event_type in ("funding", "acquisition", "leadership")],
        "tech_activity": [brief(x) for x in shown if x.source == "github"],
        "sentiment": {"items": len(recent),
                      "mean": round(sum(x.sentiment for x in recent) / len(recent), 3) if recent else None,
                      "positive": sum(1 for x in recent if x.sentiment > 0),
                      "negative": sum(1 for x in recent if x.sentiment < 0),
                      "method": "lexicon (title + summary), last 90 days"},
        "possible_matches": [{**brief(x), "resolution_reasons": x.resolution_reasons} for x in items
                             if x.resolution == "possible" and x.review_status == "pending"],
        "coverage": {"sources": cov, "checked": sum(1 for v in cov if v["status"] == "ok"), "total": len(cov),
                     "last_checked": max((v["checked_at"] for v in cov), default=None)},
    }


def timeline(s: Session, cid: int) -> list[dict]:
    ev = []
    q = (select(store.Change, store.Page, store.Snapshot).join(store.Page, store.Change.page_id == store.Page.id)
         .join(store.Snapshot, store.Change.new_snapshot_id == store.Snapshot.id)
         .where(store.Page.company_id == cid, store.Change.change_type.in_(MEANINGFUL),
                store.Change.review_status != "rejected"))
    for ch, p, sn in s.execute(q):
        ev.append({"type": "change", "id": ch.id, "ts": sn.fetched_at.isoformat(), "title": f"{ch.field} {ch.change_type}: "
                   f"{ch.item_key}", "detail": ch.detail, "evidence": ch.new_evidence or ch.old_evidence, "url": p.url,
                   "source": "official site", "review_status": ch.review_status})
    for m in s.scalars(select(store.Move).where(store.Move.company_id == cid, store.Move.gate_passed.is_(True))):
        ev.append({"type": "move", "id": m.id, "ts": (m.occurred_at or m.created_at).isoformat(),
                   "title": f"{m.type.replace('_', ' ')} ({m.significance})", "detail": m.so_what,
                   "review_status": m.review_status})
    for x in s.scalars(select(store.ExternalItem).where(store.ExternalItem.company_id == cid,
                                                        store.ExternalItem.resolution == "matched",
                                                        store.ExternalItem.is_primary.is_(True),
                                                        store.ExternalItem.kind.in_(["news", "social", "release", "incident"]))):
        ev.append({"type": "external", "id": x.id, "ts": x.published_at.isoformat() if x.published_at else None,
                   "title": x.title, "detail": x.summary, "url": x.url, "source": x.publisher or x.source,
                   "reliability": x.reliability, "event_type": x.event_type, "review_status": x.review_status,
                   "also_reported_by": x.also_reported_by})
    return sorted(ev, key=lambda e: e["ts"] or "", reverse=True)


# ---- API ---------------------------------------------------------------------------------------------------------------
router = APIRouter(tags=["external"])


def http_for(ctx: Ctx, c: store.Company) -> Http:
    if ctx.online:
        return Http(ctx.settings)
    from ..workspace import demo_dir

    return MockHttp(demo_dir(ctx.settings) / "connectors" / slug(c.name), ctx.settings)


@router.post("/companies/{cid}/external/refresh")
def refresh_route(cid: int, s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    c = get_or_404(s, store.Company, cid)
    return refresh(s, c, http_for(ctx, c), ctx)


@router.get("/companies/{cid}/360")
def c360_route(cid: int, s: Session = Depends(db)):
    return company_360(s, cid)


@router.get("/companies/{cid}/timeline")
def timeline_route(cid: int, s: Session = Depends(db)):
    get_or_404(s, store.Company, cid)
    return timeline(s, cid)


@router.get("/external/items")
def items_route(company_id: int | None = None, resolution: str | None = None, s: Session = Depends(db)):
    q = select(store.ExternalItem).order_by(store.ExternalItem.published_at.desc().nullslast())
    if company_id:
        q = q.where(store.ExternalItem.company_id == company_id)
    if resolution:
        q = q.where(store.ExternalItem.resolution == resolution)
    return [row(x) for x in s.scalars(q)]


class ExtReview(BaseModel):
    action: Literal["confirm", "reject"]


@router.post("/external/{xid}/review")
def review_route(xid: int, body: ExtReview, s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    x = get_or_404(s, store.ExternalItem, xid)
    if body.action == "confirm":
        x.review_status, x.resolution = "confirmed", "matched"  # "possible match - confirm?" -> human said yes
        c = s.get(store.Company, x.company_id)
        _dedupe(s, c)
        s.commit()
        alerts.on_external(s, ctx, [x.id])
    else:
        x.review_status = "rejected"
        s.commit()
    return row(x)


@router.get("/connectors")
def connectors_route(s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    from .grounding import month, usage

    out = []
    for con in connectors_for(s):
        ok, hint = con.available(ctx.settings)
        out.append({"name": con.name, "enabled": ok, "requires": con.requires, "hint": hint,
                    "mode": "live" if ctx.online else "recorded (demo, offline)"})
    return {"connectors": out, "grounding_usage": {"month": month(), "calls": usage(s),
                                                   "cap": ctx.settings.grounding_monthly_cap}}
