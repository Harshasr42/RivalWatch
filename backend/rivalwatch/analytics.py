"""Read-only analytics over stored runs, snapshots, changes and moves. Every number is a count or a copy of a stored value;
nothing is estimated. An empty list or None means "no data", never zero-by-default (a zero week inside the observed range
is a real count of 0)."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import store
from .api_util import db
from .change_detector import MEANINGFUL

RUN_OUTCOMES = ("ok", "unchanged", "collection_failure", "robots_blocked", "blocked_by_site",
                "extraction_failure")
AGE_BUCKETS = (("Under 1 day", 1), ("1 to 3 days", 3), ("3 to 7 days", 7), ("7 days or more", None))


def _utc(ts: datetime) -> datetime:
    """SQLite returns naive datetimes for timezone columns; everything is stored as UTC."""
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def _week_start(ts: datetime) -> date:
    d = _utc(ts).date()
    return d - timedelta(days=d.weekday())  # Monday


def changes_over_time(s: Session) -> dict:
    """Meaningful changes (Added / Removed / Modified) per week of detection, per company. Empty weeks inside the range are 0."""
    rows = s.execute(
        select(store.Change.created_at, store.Page.company_id)
        .join(store.Page, store.Change.page_id == store.Page.id)
        .where(store.Change.change_type.in_(MEANINGFUL))
    ).all()
    if not rows:
        return {"weeks": [], "companies": []}
    counts: dict[date, Counter] = defaultdict(Counter)
    for ts, cid in rows:
        counts[_week_start(ts)][cid] += 1
    weeks, d = [], min(counts)
    while d <= max(counts):
        c = counts.get(d, Counter())
        weeks.append({"week": d.isoformat(), "total": sum(c.values()), "by_company": {str(k): v for k, v in c.items()}})
        d += timedelta(days=7)
    used = {cid for ts, cid in rows}
    companies = [
        {"id": c.id, "name": c.name, "is_baseline": c.is_baseline}
        for c in s.scalars(select(store.Company).where(store.Company.id.in_(used)).order_by(store.Company.name))
    ]
    return {"weeks": weeks, "companies": companies}


def change_mix(s: Session) -> dict:
    """What kind of thing changed: meaningful changes grouped by profile field and by change type."""
    by_field = s.execute(
        select(store.Change.field, func.count()).where(store.Change.change_type.in_(MEANINGFUL)).group_by(store.Change.field)
    ).all()
    by_type = s.execute(
        select(store.Change.change_type, func.count())
        .where(store.Change.change_type.in_(MEANINGFUL))
        .group_by(store.Change.change_type)
    ).all()
    return {
        "total": sum(n for _, n in by_field),
        "by_field": sorted(({"field": f, "count": n} for f, n in by_field), key=lambda x: (-x["count"], x["field"])),
        "by_type": {t: n for t, n in by_type},
    }


def pricing_history(s: Session) -> dict:
    """Price of each plan over time, copied from stored profiles of ok/unchanged snapshots. One series per page, plan,
    currency and period (currencies are never mixed). A plan with no stated price ("contact sales") has no point."""
    rows = s.execute(
        select(store.Snapshot.fetched_at, store.Snapshot.profile, store.Page.id, store.Page.url, store.Page.company_id)
        .join(store.Page, store.Snapshot.page_id == store.Page.id)
        .where(store.Snapshot.status.in_(["ok", "unchanged"]), store.Snapshot.profile.is_not(None))
        .order_by(store.Snapshot.id)
    ).all()
    series: dict[tuple, dict[str, float]] = defaultdict(dict)
    meta: dict[tuple, dict] = {}
    for ts, profile, pid, url, cid in rows:
        for tier in (profile or {}).get("pricing_tiers") or []:
            price = tier.get("price")
            if price is None:
                continue
            key = (pid, tier.get("name") or "", tier.get("currency"), tier.get("period"))
            series[key][_utc(ts).date().isoformat()] = price  # latest snapshot of the day wins (rows are ordered by id)
            meta[key] = {"company_id": cid, "page_id": pid, "url": url, "plan": key[1], "currency": key[2], "period": key[3]}
    out = []
    for key, by_day in series.items():
        pts = [{"date": d, "price": by_day[d]} for d in sorted(by_day)]
        first, last = pts[0]["price"], pts[-1]["price"]
        out.append(
            {
                **meta[key],
                "points": pts,
                "first": first,
                "latest": last,
                "delta": round(last - first, 4),
                "pct": round(100 * (last - first) / first, 1) if first else None,
                "moved": len({p["price"] for p in pts}) > 1,
            }
        )
    out.sort(key=lambda x: (not x["moved"], -abs(x["pct"] or 0), x["company_id"], x["plan"]))
    return {"plans": out}


def run_reliability(s: Session) -> dict:
    """Run outcomes and page outcomes summed over every stored run. Page outcomes partition `attempted`."""
    runs = list(s.scalars(select(store.Run)))
    pages = Counter()
    for r in runs:
        st = r.stats or {}
        pages["attempted"] += st.get("attempted", 0)
        for k in RUN_OUTCOMES:
            pages[k] += st.get(k, 0)
    attempted = pages["attempted"]
    return {
        "runs": {"total": len(runs), **{k: sum(1 for r in runs if r.status == k) for k in ("done", "failed", "running")}},
        "pages": {"attempted": attempted, **{k: pages[k] for k in RUN_OUTCOMES}},
        "page_success_rate": round((pages["ok"] + pages["unchanged"]) / attempted, 4) if attempted else None,
    }


def _age_summary(created: list[datetime], now: datetime) -> dict:
    ages = [max(0.0, (now - _utc(t)).total_seconds() / 86400) for t in created]
    counts = Counter()
    for a in ages:
        counts[next(label for label, limit in AGE_BUCKETS if limit is None or a < limit)] += 1
    return {
        "total": len(ages),
        "oldest_days": round(max(ages), 1) if ages else None,
        "buckets": [{"label": label, "count": counts[label]} for label, _ in AGE_BUCKETS],
    }


def pending_reviews(s: Session, now: datetime) -> dict:
    """Items waiting for a human decision, by age since they were created. Moves use the feed's filter (gate passed)."""
    moves = s.scalars(
        select(store.Move.created_at).where(store.Move.review_status == "pending", store.Move.gate_passed.is_(True))
    ).all()
    changes = s.scalars(
        select(store.Change.created_at).where(store.Change.review_status == "pending", store.Change.change_type.in_(MEANINGFUL))
    ).all()
    return {"moves": _age_summary(list(moves), now), "changes": _age_summary(list(changes), now)}


def build(s: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    return {
        "generated_at": now.isoformat(),
        "changes_over_time": changes_over_time(s),
        "change_mix": change_mix(s),
        "pricing_history": pricing_history(s),
        "run_reliability": run_reliability(s),
        "pending_reviews": pending_reviews(s, now),
    }


router = APIRouter(tags=["analytics"])


@router.get("/analytics")
def analytics_route(s: Session = Depends(db)):
    return build(s)
