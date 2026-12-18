"""Feature 15 - alerts. Rules (any pricing change, high-significance moves, competitor X, external events) are
evaluated after runs, move detection and connector refreshes. In-app always works; Telegram and SMTP email are
optional (TELEGRAM_BOT_TOKEN/CHAT_ID, SMTP_*) and report `not_configured` with a hint, never raise."""
from __future__ import annotations

import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from . import ranking, store
from .api_util import Ctx, ctx_of, db, get_or_404, row
from .change_detector import MEANINGFUL
from .config import Settings
from .evidence import unverified_price_loss

KINDS = ("pricing_change", "high_move", "competitor", "external_event")
EXTERNAL_EVENTS = {"funding", "acquisition", "leadership", "launch", "expansion"}
EVENT_SEVERITY = {"funding": "high", "acquisition": "high", "leadership": "medium", "launch": "medium",
                  "expansion": "medium"}
DEFAULT_RULES = [("Any pricing change", "pricing_change"), ("High-significance strategic moves", "high_move"),
                 ("Funding, leadership and launch news", "external_event")]


def default_channels(settings: Settings | None) -> list[str]:
    """In-app always; Telegram / email too when they are configured (so defaults reach people, not just the app)."""
    st = settings.feature_status() if settings else {}
    return ["in_app"] + [ch for ch in ("telegram", "email") if (st.get(ch) or {}).get("enabled")]


def ensure_default_rules(s: Session, settings: Settings | None = None) -> None:
    if s.scalars(select(store.AlertRule).limit(1)).first() is None:
        for name, kind in DEFAULT_RULES:
            s.add(store.AlertRule(name=name, kind=kind, channels=default_channels(settings)))
        s.commit()


# ---- delivery ---------------------------------------------------------------------------------------------------
def send_telegram(settings: Settings, text: str, online: bool) -> str:
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return "not_configured: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID"
    if not online:
        return "skipped: demo workspace is offline"
    try:
        r = httpx.post(f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
                       json={"chat_id": settings.telegram_chat_id, "text": text[:4000],
                             "disable_web_page_preview": True}, timeout=10)
        return "sent" if r.status_code == 200 else f"error: telegram HTTP {r.status_code}"
    except httpx.HTTPError as e:
        return f"error: {type(e).__name__}"


def send_email(settings: Settings, subject: str, text: str, online: bool) -> str:
    if not (settings.smtp_host and settings.smtp_from and settings.smtp_to):
        return "not_configured: set SMTP_HOST, SMTP_FROM, SMTP_TO (and SMTP_USER/SMTP_PASSWORD if required)"
    if not online:
        return "skipped: demo workspace is offline"
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, settings.smtp_from, settings.smtp_to
    msg.set_content(text)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            if settings.smtp_port != 25:
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        return "sent"
    except (OSError, smtplib.SMTPException) as e:
        return f"error: {type(e).__name__}"


def deliver(ctx: Ctx, channels: list[str], title: str, body: str) -> dict:
    out = {"in_app": "stored"}
    if "telegram" in channels:
        out["telegram"] = send_telegram(ctx.settings, f"RivalWatch: {title}\n\n{body}", ctx.online)
    if "email" in channels:
        out["email"] = send_email(ctx.settings, f"RivalWatch: {title}", body, ctx.online)
    return out


class _Ranker:
    """Rules decide eligibility; this scores each eligible item once (before any alert on it exists, so novelty is
    judged against earlier alerts only) and decides immediate push vs digest vs in-app inbox."""

    def __init__(self, s: Session, ctx: Ctx):
        self.s, self.ctx = s, ctx
        self.prio: dict | None = None
        self.terms: list[str] = []
        self._memo: dict[tuple[str, int], tuple[float, dict, str]] = {}

    def rank(self, ref_type: str, ref_id: int, cand: ranking.Candidate) -> tuple[float, dict, str]:
        if self.prio is None:  # loaded on the first eligible item only
            self.prio, self.terms = ranking.priorities(self.s), ranking.baseline_terms(self.s)
        if (ref_type, ref_id) not in self._memo:
            total, parts = ranking.score(self.s, cand, self.prio, self.terms)
            self._memo[(ref_type, ref_id)] = (total, parts, ranking.delivery_for(
                total, self.prio, self.ctx.settings.alert_immediate_min))
        return self._memo[(ref_type, ref_id)]


def _fire(s: Session, ctx: Ctx, matched: list[store.AlertRule], company_id: int | None, ref_type: str, ref_id: int,
          title: str, body: str, ranker: _Ranker, cand: ranking.Candidate) -> int | None:
    """One alert per item, however many rules match: it is attributed to the first matching rule and delivered to
    the union of their channels (two rules never push the same change twice)."""
    if not matched or s.scalars(select(store.Alert.id).where(store.Alert.ref_type == ref_type,
                                                             store.Alert.ref_id == ref_id)).first():
        return None  # already alerted on this item (by any rule)
    channels = sorted({ch for r in matched for ch in (r.channels or ["in_app"])} | {"in_app"})
    total, parts, how = ranker.rank(ref_type, ref_id, cand)
    sent = deliver(ctx, channels, title, body) if how == "immediate" else \
        {"in_app": "stored", **{ch: f"queued: {how}" for ch in channels if ch != "in_app" and how == "digest"}}
    a = store.Alert(rule_id=matched[0].id, company_id=company_id, title=title, body=body, ref_type=ref_type,
                    ref_id=ref_id, deliveries=sent, score=total, score_parts={**parts, "rules": [r.id for r in matched]},
                    delivery=how, topic=cand.topic, dedupe_key=cand.key[:300])
    s.add(a)
    s.flush()
    return a.id


def _rules(s: Session, settings: Settings | None = None) -> list[store.AlertRule]:
    ensure_default_rules(s, settings)
    return list(s.scalars(select(store.AlertRule).where(store.AlertRule.enabled.is_(True))))


def _name(s: Session, cid: int | None) -> str:
    c = s.get(store.Company, cid) if cid else None
    return c.name if c else "competitor"


# ---- triggers ---------------------------------------------------------------------------------------------------
def on_changes(s: Session, ctx: Ctx, change_ids: list[int]) -> list[int]:
    if not change_ids:
        return []
    out = []
    rules = _rules(s, ctx.settings)
    ranker = _Ranker(s, ctx)
    for ch, p in s.execute(select(store.Change, store.Page).join(store.Page, store.Change.page_id == store.Page.id)
                           .where(store.Change.id.in_(change_ids), store.Change.change_type.in_(MEANINGFUL),
                                  ~unverified_price_loss())):  # a price that vanished from a bad capture is not an alert
        name = _name(s, p.company_id)
        pricing = ch.field.startswith("pricing_tiers")
        detail = (f"{ch.item_key}: {ch.price_old:g} -> {ch.price_new:g} ({ch.price_pct:+.1f}%)"
                  if ch.price_old is not None and ch.price_new is not None and ch.price_pct is not None
                  else f"{ch.item_key}: {ch.old_value or '-'} -> {ch.new_value or '-'}")
        ev = (ch.new_evidence or ch.old_evidence or "")[:240]
        body = f"{name} {ch.field} {ch.change_type} - {detail}\nEvidence: \"{ev}\"\n{p.url}"
        topic = ranking.topic_for("change", ch.field)
        cand = ranking.Candidate(p.company_id, topic, ch.impact_severity or "medium", f"{ch.field} {detail} {ev}",
                                 1.0, ch.confidence_score, f"{topic}|{ch.field}|{ch.item_key}")
        matched = [r for r in rules if (r.kind == "pricing_change" and pricing and r.company_id in (None, p.company_id))
                   or (r.kind == "competitor" and r.company_id == p.company_id)]
        if (aid := _fire(s, ctx, matched, p.company_id, "change", ch.id, f"{name}: {ch.field} {ch.change_type}", body,
                         ranker, cand)):
            out.append(aid)
    s.commit()
    return out


def on_moves(s: Session, ctx: Ctx, move_ids: list[int]) -> list[int]:
    if not move_ids:
        return []
    out = []
    rules = _rules(s, ctx.settings)
    ranker = _Ranker(s, ctx)
    for m in s.scalars(select(store.Move).where(store.Move.id.in_(move_ids), store.Move.gate_passed.is_(True))):
        name = _name(s, m.company_id)
        ev = s.scalars(select(store.MoveEvidence).where(store.MoveEvidence.move_id == m.id).limit(1)).first()
        body = f"{name}: {m.type.replace('_', ' ')} ({m.significance}) - {m.so_what}"
        if ev:
            body += f"\nEvidence: \"{(ev.excerpt or '')[:240]}\"\n{ev.url or ''}"
        rel = [1.0 if kind != "external" else (r or 0.0) for kind, r in s.execute(  # official evidence = 1.0
            select(store.MoveEvidence.kind, store.MoveEvidence.reliability).where(store.MoveEvidence.move_id == m.id))]
        topic = ranking.topic_for("move", m.type)
        cand = ranking.Candidate(m.company_id, topic, m.significance, body, max(rel, default=0.5), m.confidence,
                                 f"{topic}|move|{m.type}")
        matched = [r for r in rules if (r.kind == "high_move" and m.significance == "high"
                                        and r.company_id in (None, m.company_id))
                   or (r.kind == "competitor" and r.company_id == m.company_id)]
        if (aid := _fire(s, ctx, matched, m.company_id, "move", m.id, f"{name}: {m.type.replace('_', ' ')}", body,
                         ranker, cand)):
            out.append(aid)
    s.commit()
    return out


def on_external(s: Session, ctx: Ctx, item_ids: list[int]) -> list[int]:
    if not item_ids:
        return []
    out = []
    rules = _rules(s, ctx.settings)
    ranker = _Ranker(s, ctx)
    for x in s.scalars(select(store.ExternalItem).where(store.ExternalItem.id.in_(item_ids),
                                                        store.ExternalItem.resolution == "matched",
                                                        store.ExternalItem.is_primary.is_(True))):
        name = _name(s, x.company_id)
        body = f"{name} in the news ({x.publisher or x.source}, reliability {x.reliability:.1f}): {x.title}\n{x.url}"
        topic = ranking.topic_for("external", x.event_type)
        cand = ranking.Candidate(x.company_id, topic, EVENT_SEVERITY.get(x.event_type or "", "low"), body,
                                 x.reliability, None, f"{topic}|news|{x.event_type}|{x.title.lower()[:200]}")
        matched = [r for r in rules if (r.kind == "external_event" and x.event_type in EXTERNAL_EVENTS
                                        and r.company_id in (None, x.company_id))
                   or (r.kind == "competitor" and r.company_id == x.company_id)]
        if (aid := _fire(s, ctx, matched, x.company_id, "external", x.id, f"{name}: {x.event_type or 'news'}", body,
                         ranker, cand)):
            out.append(aid)
    s.commit()
    return out


# ---- digest -------------------------------------------------------------------------------------------------------
DIGEST_KEY = "alerts_digest_last_sent"
DIGEST_MAX_LINES = 25


def send_digest(s: Session, ctx: Ctx, force: bool = False) -> dict:
    """One message with every alert queued for the digest, highest score first; each alert is sent once.
    Runs daily from the scheduler; with frequency=weekly it sends only when 7 days passed since the last digest."""
    prio = ranking.priorities(s)
    last = s.get(store.Setting, DIGEST_KEY)
    if not force and prio["delivery"].get("frequency") == "weekly" and last and \
            store.now() - datetime.fromisoformat(last.value) < timedelta(days=7) - timedelta(hours=1):
        return {"sent": 0, "skipped": "weekly digest not due"}
    pending = list(s.scalars(select(store.Alert).where(store.Alert.delivery == "digest",
                                                       store.Alert.digest_sent_at.is_(None))
                             .order_by(store.Alert.score.desc(), store.Alert.id.desc())))
    if not pending:
        return {"sent": 0}
    rules = {r.id: r for r in s.scalars(select(store.AlertRule))}
    channels = sorted({ch for a in pending for rid in ((a.score_parts or {}).get("rules") or [a.rule_id])
                       if rid in rules for ch in rules[rid].channels or []})
    lines = [f"[{a.score or 0:.2f}] {a.title}" for a in pending[:DIGEST_MAX_LINES]]
    if len(pending) > DIGEST_MAX_LINES:
        lines.append(f"... and {len(pending) - DIGEST_MAX_LINES} more in the RivalWatch inbox")
    result = deliver(ctx, channels, f"{len(pending)} competitor alert(s) in your digest", "\n".join(lines))
    ts = store.now()
    for a in pending:
        a.digest_sent_at = ts
        a.deliveries = {**(a.deliveries or {}), **{k: f"digest: {v}" for k, v in result.items() if k != "in_app"}}
    s.merge(store.Setting(key=DIGEST_KEY, value=ts.isoformat()))
    s.commit()
    return {"sent": len(pending), "channels": result}


# ---- API ---------------------------------------------------------------------------------------------------------
router = APIRouter(tags=["alerts"])
Channel = Literal["in_app", "telegram", "email"]


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["pricing_change", "high_move", "competitor", "external_event"]
    company_id: int | None = None
    channels: list[Channel] = Field(default_factory=lambda: ["in_app"])
    enabled: bool = True


class RulePatch(BaseModel):
    name: str | None = None
    channels: list[Channel] | None = None
    enabled: bool | None = None


@router.get("/alert-rules")
def rules_route(s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    ensure_default_rules(s, ctx.settings)
    st = ctx.settings.feature_status()
    return {"rules": [row(r) for r in s.scalars(select(store.AlertRule).order_by(store.AlertRule.id))],
            "channels": {"in_app": {"enabled": True, "hint": None}, "telegram": st["telegram"], "email": st["email"]}}


@router.post("/alert-rules", status_code=201)
def create_rule(body: RuleIn, s: Session = Depends(db)):
    if body.kind == "competitor" and not body.company_id:
        raise HTTPException(422, "a 'competitor' rule needs company_id")
    r = store.AlertRule(**body.model_dump())
    s.add(r)
    s.commit()
    return row(r)


@router.patch("/alert-rules/{rid}")
def patch_rule(rid: int, body: RulePatch, s: Session = Depends(db)):
    r = get_or_404(s, store.AlertRule, rid)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(r, k, v)
    s.commit()
    return row(r)


@router.delete("/alert-rules/{rid}", status_code=204)
def delete_rule(rid: int, s: Session = Depends(db)):
    s.delete(get_or_404(s, store.AlertRule, rid))
    s.commit()


@router.get("/alerts")
def alerts_route(unread: bool = False, limit: int = 100, sort: Literal["score", "recent"] = "score",
                 s: Session = Depends(db)):
    order = (store.Alert.score.desc().nulls_last(), store.Alert.id.desc()) if sort == "score" else (store.Alert.id.desc(),)
    q = select(store.Alert).order_by(*order).limit(min(limit, 1000))
    if unread:
        q = q.where(store.Alert.read.is_(False))
    return [row(a) for a in s.scalars(q)]


@router.get("/alerts/unread-count")
def unread_count_route(s: Session = Depends(db)):
    """True number of unread alerts: GET /alerts is capped at `limit`, so a count of its rows undercounts."""
    return {"count": s.scalar(select(func.count(store.Alert.id)).where(store.Alert.read.is_(False))) or 0}


@router.post("/alerts/read-all")
def read_all_route(s: Session = Depends(db)):
    """Mark every unread alert read, not just the newest page the list shows."""
    n = s.execute(update(store.Alert).where(store.Alert.read.is_(False)).values(read=True)).rowcount
    s.commit()
    return {"updated": n}


@router.delete("/alerts/read")
def clear_read_route(s: Session = Depends(db)):
    """Clear the inbox: delete alerts already read. Unread ones are never deleted."""
    n = s.execute(delete(store.Alert).where(store.Alert.read.is_(True))).rowcount
    s.commit()
    return {"deleted": n}


@router.post("/alerts/{aid}/read")
def read_route(aid: int, s: Session = Depends(db)):
    a = get_or_404(s, store.Alert, aid)
    a.read = True
    s.commit()
    return row(a)


class FeedbackIn(BaseModel):
    relevant: bool
    reason: Literal["not_my_market", "cosmetic", "duplicate", "inaccurate", "already_known", "other"] | None = None
    note: str | None = Field(default=None, max_length=500)


@router.post("/alerts/{aid}/feedback", status_code=201)
def feedback_route(aid: int, body: FeedbackIn, s: Session = Depends(db)):
    """Relevant / not relevant (+ reason). Future alerts for the same competitor and topic score higher / lower."""
    a = get_or_404(s, store.Alert, aid)
    if not body.relevant and body.reason is None:
        raise HTTPException(422, "say why it is not relevant (reason)")
    s.add(store.AlertFeedback(alert_id=a.id, company_id=a.company_id, topic=a.topic or "product",
                              relevant=body.relevant, reason=body.reason, note=body.note))
    a.read = True
    s.commit()
    factor, counts = ranking.feedback_factor(s, a.company_id, a.topic or "product")
    return {"alert_id": a.id, "feedback_factor": round(factor, 3), "counts": counts}


class DeliveryIn(BaseModel):
    mode: Literal["immediate", "digest"] = "immediate"
    frequency: Literal["daily", "weekly"] = "daily"


class PrioritiesIn(BaseModel):
    topics: dict[Literal["pricing", "product", "positioning", "hiring", "funding_leadership", "expansion"],
                 Annotated[float, Field(ge=0, le=1)]] = Field(default_factory=dict)
    keywords: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]] = \
        Field(default_factory=list, max_length=50)
    competitors: dict[str, Annotated[float, Field(ge=0, le=1.5)]] = Field(default_factory=dict)
    delivery: DeliveryIn = Field(default_factory=DeliveryIn)


@router.get("/priorities")
def get_priorities(s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).first()
    return {**ranking.priorities(s), "has_baseline": base is not None, "customized": bool(base and base.priorities),
            "immediate_min": ctx.settings.alert_immediate_min, "reasons": list(ranking.FEEDBACK_REASONS)}


@router.put("/priorities")
def put_priorities(body: PrioritiesIn, s: Session = Depends(db)):
    base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).first()
    if base is None:
        raise HTTPException(409, "set your own company (baseline) first: priorities are stored on it")
    known = {str(i) for i in s.scalars(select(store.Company.id))}
    if bad := [k for k in body.competitors if k not in known]:
        raise HTTPException(422, f"unknown competitor id(s): {', '.join(bad)}")
    base.priorities = body.model_dump()
    s.commit()
    return ranking.priorities(s)


@router.post("/alerts/digest")
def digest_route(s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    """Send the pending digest now (also runs daily from the scheduler)."""
    return send_digest(s, ctx, force=True)


class TestIn(BaseModel):
    channel: Literal["telegram", "email"]


@router.post("/alerts/test")
def test_route(body: TestIn, ctx: Ctx = Depends(ctx_of)):
    text = "Test alert from RivalWatch - delivery works."
    res = (send_telegram(ctx.settings, text, ctx.online) if body.channel == "telegram"
           else send_email(ctx.settings, "RivalWatch test alert", text, ctx.online))
    return {"channel": body.channel, "result": res}
