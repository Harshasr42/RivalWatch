"""Feature 13 - hiring signals from careers pages: open roles per department and location over time, deltas, trend.
Deterministic over the extracted open_roles (each role keeps its evidence excerpt)."""
from __future__ import annotations

import re
from collections import Counter

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import store
from .api_util import db, get_or_404
from .ingest.connectors.ats import seniority  # same title rules for ATS boards and careers pages

# Only used when the page states no department; inferred values are marked as such.
DEPT_RULES = [
    ("Engineering", r"engineer|developer|sre|devops|architect|reliability|backend|frontend|full.?stack"),
    ("Data & ML", r"machine learning|\bml\b|data scien|data engineer|\bai\b"),
    ("Design", r"design|ux|ui\b"), ("Product", r"product manager|product lead|\bpm\b"),
    ("Sales", r"account executive|sales|business development|\bsdr\b|\bbdr\b"),
    ("Marketing", r"marketing|growth|content|brand"), ("Support", r"support|customer success|success manager"),
    ("Finance", r"finance|account(ant|ing)|controller|revenue"), ("People", r"recruit|people|talent|\bhr\b"),
    ("Partnerships", r"partner"),
]
GROWING, SHRINKING = 2, -2  # absolute role delta (or +/-20%) that labels a trend


def department(role: dict) -> tuple[str, bool]:
    if role.get("department"):
        return role["department"].strip(), False
    t = (role.get("title") or "").lower()
    for dept, pat in DEPT_RULES:
        if re.search(pat, t):
            return dept, True
    return "Other", True


def summarize(roles: list[dict]) -> dict:
    depts = Counter(department(r)[0] for r in roles)
    locs = Counter((r.get("location") or "unspecified").strip() for r in roles)
    levels = Counter(seniority(r.get("title") or "") for r in roles)
    return {"total": len(roles), "by_department": dict(depts.most_common()), "by_location": dict(locs.most_common()),
            "by_seniority": dict(levels.most_common()),
            "inferred_departments": sum(1 for r in roles if department(r)[1])}


def trend(first: dict, last: dict) -> dict:
    d = last["total"] - first["total"]
    pct = round(100 * d / first["total"], 1) if first["total"] else None
    label = ("growing" if d >= GROWING or (pct is not None and pct >= 20 and d > 0) else
             "shrinking" if d <= SHRINKING or (pct is not None and pct <= -20 and d < 0) else "stable")
    fd, ld = first["by_department"], last["by_department"]
    return {"delta": d, "delta_pct": pct, "label": label,
            "department_deltas": {k: ld.get(k, 0) - fd.get(k, 0) for k in sorted(set(fd) | set(ld))
                                  if ld.get(k, 0) != fd.get(k, 0)},
            "new_departments": sorted(set(ld) - set(fd)), "vanished_departments": sorted(set(fd) - set(ld)),
            "new_locations": sorted(set(last["by_location"]) - set(first["by_location"]))}


def company_hiring(s: Session, cid: int) -> dict:
    pages = [p for p in s.scalars(select(store.Page).where(store.Page.company_id == cid, store.Page.kind == "careers"))]
    by_day: dict[str, dict[int, tuple[store.Snapshot, list]]] = {}
    for p in pages:
        for snap in s.scalars(select(store.Snapshot).where(store.Snapshot.page_id == p.id,
                                                           store.Snapshot.status.in_(["ok", "unchanged"]),
                                                           store.Snapshot.profile.is_not(None))
                              .order_by(store.Snapshot.id)):
            by_day.setdefault(snap.fetched_at.date().isoformat(), {})[p.id] = (snap, snap.profile.get("open_roles", []))
    series, latest_by_page = [], {}
    for day in sorted(by_day):
        latest_by_page.update(by_day[day])  # carry forward pages not re-checked that day
        roles = [r | {"snapshot_id": sn.id} for sn, rs in latest_by_page.values() for r in rs]
        series.append({"date": day, **summarize(roles), "snapshots": sorted(sn.id for sn, _ in latest_by_page.values())})
    out = {"company_id": cid, "careers_pages": [p.url for p in pages],
           "sources": [{"url": p.url, "source_type": p.source_type, "tracked": p.tracked} for p in pages], "series": series,
           "current_roles": [], "trend": None}
    if not pages:
        out["hint"] = "No careers page or job board is tracked for this company (discover sources and enable one)."
    if series:
        lane = {p.id: p.source_type for p in pages}
        last_roles = [r | {"snapshot_id": sn.id, "source_type": sn.source_type or lane.get(sn.page_id)}
                      for sn, rs in latest_by_page.values() for r in rs]
        out["current_roles"] = [{**r, "department_resolved": department(r)[0], "department_inferred": department(r)[1],
                                 "seniority": seniority(r.get("title") or "")} for r in last_roles]
        out["trend"] = trend(series[0], series[-1]) if len(series) > 1 else None
    return out


router = APIRouter(tags=["hiring"])


@router.get("/companies/{cid}/hiring")
def hiring_route(cid: int, s: Session = Depends(db)):
    get_or_404(s, store.Company, cid)
    return company_hiring(s, cid)


@router.get("/hiring")
def all_route(s: Session = Depends(db)):
    out = []
    for c in s.scalars(select(store.Company).order_by(store.Company.name)):
        h = company_hiring(s, c.id)
        last = h["series"][-1] if h["series"] else None
        out.append({"company_id": c.id, "name": c.name, "is_baseline": c.is_baseline,
                    "open_roles": last["total"] if last else None, "trend": h.get("trend"),
                    "by_department": last["by_department"] if last else {}})
    return out
