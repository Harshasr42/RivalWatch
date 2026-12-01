"""Evidence pool shared by moves, battlecards, briefings and Ask: every claim those features make must cite one of these.

Refs: C<id> = detected change (official site, both snapshots), X<id> = external item (matched, primary, not rejected),
P<snapshot>.<n> = an item of the latest extracted profile.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from dataclasses import field as dc_field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import store
from .change_detector import MEANINGFUL
from .schema import Profile

OFFICIAL = 1.0


@dataclass
class Ev:
    ref: str
    kind: str  # change | external | profile
    ref_id: int
    text: str
    excerpt: str
    url: str | None
    ts: datetime | None
    reliability: float
    source: str  # "official site" | publisher / connector name
    field: str | None = None
    change_type: str | None = None
    meta: dict = dc_field(default_factory=dict)

    def line(self) -> str:
        d = self.ts.date().isoformat() if self.ts else "undated"
        return f"[{self.ref}] ({self.kind}, {d}, {self.source}, reliability {self.reliability:.1f}) {self.text}"

    def public(self) -> dict:
        d = asdict(self)
        d["ts"] = self.ts.isoformat() if self.ts else None
        return d


def change_evidence(s: Session, company_id: int, since: datetime | None = None,
                    until: datetime | None = None) -> list[Ev]:
    q = (select(store.Change, store.Page, store.Snapshot)
         .join(store.Page, store.Change.page_id == store.Page.id)
         .join(store.Snapshot, store.Change.new_snapshot_id == store.Snapshot.id)
         .where(store.Page.company_id == company_id, store.Change.change_type.in_(MEANINGFUL),
                store.Change.review_status != "rejected")
         .order_by(store.Change.id))
    if since:
        q = q.where(store.Snapshot.fetched_at >= since)
    if until:
        q = q.where(store.Snapshot.fetched_at <= until)
    out = []
    for c, p, snap in s.execute(q):
        if c.field == "pricing_tiers" and c.price_old is not None and c.price_new is not None:
            what = f"{c.item_key} price {c.price_old:g} -> {c.price_new:g} ({c.price_pct:+.1f}%)"
        elif c.change_type == "Modified":
            what = f"{c.item_key}: \"{c.old_value}\" -> \"{c.new_value}\""
        else:
            what = f"{c.item_key}" + (f" ({c.new_value or c.old_value})" if (c.new_value or c.old_value) not in
                                       (None, c.item_key) else "")
        out.append(Ev(ref=f"C{c.id}", kind="change", ref_id=c.id, text=f"{p.kind} page, {c.field} {c.change_type}: {what}",
                      excerpt=c.new_evidence or c.old_evidence or "", url=p.url, ts=snap.fetched_at,
                      reliability=OFFICIAL, source="official site", field=c.field, change_type=c.change_type,
                      meta={"item_key": c.item_key, "price_pct": c.price_pct, "page_kind": p.kind,
                            "new_value": c.new_value, "old_value": c.old_value, "review_status": c.review_status}))
    return out


def external_evidence(s: Session, company_id: int, since: datetime | None = None,
                      until: datetime | None = None) -> list[Ev]:
    q = (select(store.ExternalItem)
         .where(store.ExternalItem.company_id == company_id, store.ExternalItem.resolution == "matched",
                store.ExternalItem.is_primary.is_(True), store.ExternalItem.review_status != "rejected")
         .order_by(store.ExternalItem.published_at))
    if since:
        q = q.where(store.ExternalItem.published_at >= since)
    if until:
        q = q.where(store.ExternalItem.published_at <= until)
    out = []
    for x in s.scalars(q):
        also = f" (also reported by {len(x.also_reported_by)} other source(s))" if x.also_reported_by else ""
        out.append(Ev(ref=f"X{x.id}", kind="external", ref_id=x.id,
                      text=f"{x.source} {x.kind}{' [' + x.event_type + ']' if x.event_type else ''}: {x.title}{also}",
                      excerpt=x.summary or x.title, url=x.url, ts=x.published_at, reliability=x.reliability,
                      source=x.publisher or x.source, meta={"event_type": x.event_type, "source": x.source,
                                                            "sentiment": x.sentiment, "kind": x.kind}))
    return out


def latest_snapshots(s: Session, company_id: int) -> list[tuple[store.Page, store.Snapshot]]:
    out = []
    for p in s.scalars(select(store.Page).where(store.Page.company_id == company_id).order_by(store.Page.id)):
        snap = store.latest_profile_snapshot(s, p.id)
        if snap:
            out.append((p, snap))
    return out


def profile_evidence(s: Session, company_id: int) -> list[Ev]:
    out = []
    for p, snap in latest_snapshots(s, company_id):
        for i, (f, key, it) in enumerate(Profile.model_validate(snap.profile).items()):
            val = getattr(it, "value", None) or key
            if f == "pricing_tiers":
                price = "custom / contact sales" if it.price is None else f"{it.currency or ''} {it.price:g}/{it.period or '?'}"
                val = f"{it.name}: {price.strip()}; includes {', '.join(it.included) or 'n/a'}"
            elif f == "open_roles":
                val = ", ".join(x for x in (it.title, it.department, it.location) if x)
            out.append(Ev(ref=f"P{snap.id}.{i}", kind="profile", ref_id=snap.id, text=f"{p.kind} page, {f}: {val}",
                          excerpt=it.evidence, url=p.url, ts=snap.fetched_at, reliability=OFFICIAL,
                          source="official site", field=f, meta={"key": key}))
    return out


def merged_profile(s: Session, company_id: int) -> dict:
    """Union of the latest profile of every page: value_proposition/target_market from the home page first."""
    snaps = latest_snapshots(s, company_id)
    snaps.sort(key=lambda ps: (ps[0].kind != "home", ps[0].id))
    out: dict = {"value_proposition": None, "target_market": None, "features": [], "pricing_tiers": [],
                 "open_roles": [], "sources": []}
    seen: dict[str, set] = {"features": set(), "pricing_tiers": set(), "open_roles": set()}
    for p, snap in snaps:
        prof = snap.profile
        out["sources"].append({"page_id": p.id, "url": p.url, "kind": p.kind, "snapshot_id": snap.id,
                               "fetched_at": snap.fetched_at.isoformat()})
        for f in ("value_proposition", "target_market"):
            if out[f] is None and prof.get(f):
                out[f] = {**prof[f], "snapshot_id": snap.id, "url": p.url}
        for f, k in (("features", "value"), ("pricing_tiers", "name"), ("open_roles", "title")):
            for it in prof.get(f) or []:
                key = (it.get(k) or "").strip().lower()
                if key and key not in seen[f]:
                    seen[f].add(key)
                    out[f].append({**it, "snapshot_id": snap.id, "url": p.url})
    return out
