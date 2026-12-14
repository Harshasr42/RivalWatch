"""Feature 15 - alerts. Rules (any pricing change, high-significance moves, competitor X, external events) are
evaluated after runs, move detection and connector refreshes. In-app always works; Telegram and SMTP email are
optional (TELEGRAM_BOT_TOKEN/CHAT_ID, SMTP_*) and report `not_configured` with a hint, never raise."""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from . import store
from .api_util import Ctx, ctx_of, db, get_or_404, row
from .change_detector import MEANINGFUL
from .config import Settings
from .evidence import unverified_price_loss

KINDS = ("pricing_change", "high_move", "competitor", "external_event")
EXTERNAL_EVENTS = {"funding", "acquisition", "leadership", "launch", "expansion"}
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


def _fire(s: Session, ctx: Ctx, rule: store.AlertRule, company_id: int | None, ref_type: str, ref_id: int,
          title: str, body: str) -> int | None:
    if s.scalars(select(store.Alert.id).where(store.Alert.rule_id == rule.id, store.Alert.ref_type == ref_type,
                                              store.Alert.ref_id == ref_id)).first():
        return None  # this rule already alerted on this item (also enforced by a unique constraint)
    a = store.Alert(rule_id=rule.id, company_id=company_id, title=title, body=body, ref_type=ref_type, ref_id=ref_id,
                    deliveries=deliver(ctx, rule.channels or ["in_app"], title, body))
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
        for r in rules:
            if (r.kind == "pricing_change" and pricing and (r.company_id in (None, p.company_id))) or \
                    (r.kind == "competitor" and r.company_id == p.company_id):
                if (aid := _fire(s, ctx, r, p.company_id, "change", ch.id, f"{name}: {ch.field} {ch.change_type}", body)):
                    out.append(aid)
    s.commit()
    return out


def on_moves(s: Session, ctx: Ctx, move_ids: list[int]) -> list[int]:
    if not move_ids:
        return []
    out = []
    rules = _rules(s, ctx.settings)
    for m in s.scalars(select(store.Move).where(store.Move.id.in_(move_ids), store.Move.gate_passed.is_(True))):
        name = _name(s, m.company_id)
        ev = s.scalars(select(store.MoveEvidence).where(store.MoveEvidence.move_id == m.id).limit(1)).first()
        body = f"{name}: {m.type.replace('_', ' ')} ({m.significance}) - {m.so_what}"
        if ev:
            body += f"\nEvidence: \"{(ev.excerpt or '')[:240]}\"\n{ev.url or ''}"
        for r in rules:
            if (r.kind == "high_move" and m.significance == "high" and r.company_id in (None, m.company_id)) or \
                    (r.kind == "competitor" and r.company_id == m.company_id):
                if (aid := _fire(s, ctx, r, m.company_id, "move", m.id, f"{name}: {m.type.replace('_', ' ')}", body)):
                    out.append(aid)
    s.commit()
    return out


def on_external(s: Session, ctx: Ctx, item_ids: list[int]) -> list[int]:
    if not item_ids:
        return []
    out = []
    rules = _rules(s, ctx.settings)
    for x in s.scalars(select(store.ExternalItem).where(store.ExternalItem.id.in_(item_ids),
                                                        store.ExternalItem.resolution == "matched",
                                                        store.ExternalItem.is_primary.is_(True))):
        name = _name(s, x.company_id)
        body = f"{name} in the news ({x.publisher or x.source}, reliability {x.reliability:.1f}): {x.title}\n{x.url}"
        for r in rules:
            if (r.kind == "external_event" and x.event_type in EXTERNAL_EVENTS and r.company_id in (None, x.company_id)) \
                    or (r.kind == "competitor" and r.company_id == x.company_id):
                if (aid := _fire(s, ctx, r, x.company_id, "external", x.id, f"{name}: {x.event_type or 'news'}", body)):
                    out.append(aid)
    s.commit()
    return out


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
def alerts_route(unread: bool = False, limit: int = 100, s: Session = Depends(db)):
    q = select(store.Alert).order_by(store.Alert.id.desc()).limit(min(limit, 1000))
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


class TestIn(BaseModel):
    channel: Literal["telegram", "email"]


@router.post("/alerts/test")
def test_route(body: TestIn, ctx: Ctx = Depends(ctx_of)):
    text = "Test alert from RivalWatch - delivery works."
    res = (send_telegram(ctx.settings, text, ctx.online) if body.channel == "telegram"
           else send_email(ctx.settings, "RivalWatch test alert", text, ctx.online))
    return {"channel": body.channel, "result": res}
