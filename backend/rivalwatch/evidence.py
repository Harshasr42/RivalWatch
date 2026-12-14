"""Evidence pool shared by moves, battlecards, briefings and Ask: every claim those features make must cite one of these.

Refs: C<id> = detected change (official site, both snapshots), X<id> = external item (matched, primary, not rejected),
P<snapshot>.<n> = an item of the latest extracted profile, M<id> = a stored move (battlecards / briefings).

Evidence Gate (verify_citations / gate_lines), applied before a move, battlecard or briefing is saved:
  * a citation is valid only if its ref is in the pool AND carries a timestamp (snapshot fetched_at / published_at)
  * rejected   - no valid citation: the claim is dropped (moves: stored hidden, gate_passed=False)
  * downgraded - valid citations, but none anchored on an official-site snapshot (only external items, or only moves
                 that were not themselves verified): kept, flagged for the reviewer
  * verified   - at least one valid anchor: a Change (moves require this), or for card / briefing lines a Change,
                 a profile item of a timestamped snapshot, or a verified move
Nothing the gate passes is published: moves stay pending human review until a person confirms them.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from dataclasses import field as dc_field
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from . import store
from .change_detector import BASELINE_NOTE, MEANINGFUL, norm_tier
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


def ev_from_public(d: dict) -> Ev:
    """Inverse of Ev.public(), for re-gating evidence stored inside a battlecard / briefing."""
    return Ev(**{**d, "ts": datetime.fromisoformat(d["ts"]) if d.get("ts") else None})


VERIFIED, DOWNGRADED, REJECTED = "verified", "downgraded", "rejected"
PENDING_HUMAN_REVIEW = "pending"  # stored review_status of every new strategic output


@dataclass
class Verdict:
    status: str  # verified | downgraded | rejected
    valid: list[str]  # cited refs that resolve and carry a timestamp
    reasons: list[str] = dc_field(default_factory=list)

    def public(self) -> dict:
        return asdict(self)


def _anchors(e: Ev, require_change: bool) -> bool:
    if e.kind == "change":
        return True
    if require_change:
        return False
    return e.kind == "profile" or (e.kind == "move" and bool(e.meta.get("verified")))


def verify_citations(refs: list[str], pool: dict[str, Ev], require_change: bool = False) -> Verdict:
    refs = list(dict.fromkeys(refs or []))
    reasons = []
    if unknown := [r for r in refs if r not in pool]:
        reasons.append(f"unknown refs {unknown}")
    if undated := [r for r in refs if r in pool and pool[r].ts is None]:
        reasons.append(f"refs without a timestamp {undated}")
    valid = [r for r in refs if r in pool and pool[r].ts is not None]
    if not valid:
        return Verdict(REJECTED, [], reasons or ["no citation"])
    if any(_anchors(pool[r], require_change) for r in valid):
        return Verdict(VERIFIED, valid, reasons)
    need = "a detected change (C ref)" if require_change else "an official-site snapshot (C / P ref or verified move)"
    return Verdict(DOWNGRADED, valid, [*reasons, f"no citation of {need}"])


def gate_lines(sections: dict[str, list[dict]], pool: list[Ev]) -> tuple[dict[str, list[dict]], dict]:
    """Drop rejected lines, keep only valid citations, tag each kept line with its verification status."""
    pd = {e.ref: e for e in pool}
    out: dict[str, list[dict]] = {}
    report = {"dropped": [], "downgraded": 0, "verified": 0}
    for sec, lines in sections.items():
        out[sec] = []
        for ln in lines:
            v = verify_citations(ln.get("citations") or [], pd)
            if v.status == REJECTED:
                report["dropped"].append({"section": sec, "text": (ln.get("text") or "")[:120], "reasons": v.reasons})
                continue
            report[v.status] += 1
            out[sec].append({**ln, "citations": v.valid, "verification": v.status})
    return out, report


def unverified_price_loss():
    """SQL clause: a price that vanished in a low-confidence capture and was not confirmed by a reviewer."""
    return and_(or_(and_(store.Change.low_confidence.is_(True), store.Change.field == "pricing_tiers",
                         store.Change.price_old.is_not(None), store.Change.price_new.is_(None)),
                    func.coalesce(store.Change.detail, "").like(BASELINE_NOTE[:21] + "%")),  # vs a summary: unverified
                store.Change.review_status != "confirmed")


def change_evidence(s: Session, company_id: int, since: datetime | None = None,
                    until: datetime | None = None) -> list[Ev]:
    q = (select(store.Change, store.Page, store.Snapshot)
         .join(store.Page, store.Change.page_id == store.Page.id)
         .join(store.Snapshot, store.Change.new_snapshot_id == store.Snapshot.id)
         .where(store.Page.company_id == company_id, store.Change.change_type.in_(MEANINGFUL),
                store.Change.review_status != "rejected", ~unverified_price_loss())
         .order_by(store.Change.id))
    if since:
        q = q.where(store.Snapshot.fetched_at >= since)
    if until:
        q = q.where(store.Snapshot.fetched_at <= until)
    out = []
    latest: dict[int, set[str]] = {}  # page id -> tiers its newest snapshot still lists
    for c, p, snap in s.execute(q):
        if c.field == "pricing_tiers" and c.change_type == "Removed":  # contradicted by the current capture: not a fact
            if p.id not in latest:
                cur = store.latest_profile_snapshot(s, p.id)
                tiers = ((cur.profile if cur else None) or {}).get("pricing_tiers") or []
                latest[p.id] = {norm_tier(t.get("name") or "") for t in tiers}
            if norm_tier(c.item_key) in latest[p.id]:
                continue
        if c.field == "pricing_tiers" and c.price_old is not None and c.price_new is not None:
            pct = f" ({c.price_pct:+.1f}%)" if c.price_pct is not None else ""  # some stored changes have no percentage
            what = f"{c.item_key} price {c.price_old:g} -> {c.price_new:g}{pct}"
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
        cite = {"snapshot_id": snap.id, "snapshot_ts": snap.fetched_at.isoformat(), "url": p.url}
        for f in ("value_proposition", "target_market"):
            if out[f] is None and prof.get(f) and prof[f].get("evidence"):
                out[f] = {**prof[f], **cite}
        for f, k in (("features", "value"), ("pricing_tiers", "name"), ("open_roles", "title")):
            for it in prof.get(f) or []:
                key = (it.get(k) or "").strip().lower()
                if key and key not in seen[f] and it.get("evidence"):  # evidence gate: uncited items never surface
                    seen[f].add(key)
                    out[f].append({**it, **cite})
    return out
