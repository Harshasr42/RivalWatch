"""Data layer: SQLite snapshot store (SQLAlchemy 2.0, Postgres-ready)."""
from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    select,
    text,
)
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


@compiles(String, "postgresql")
def _pg_unbounded(_type, _compiler, **_kw) -> str:
    """SQLite ignores VARCHAR lengths; Postgres would reject long scraped titles/URLs. Keep SQLite's behaviour."""
    return "TEXT"


def now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Company(Base):
    __tablename__ = "companies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    base_url: Mapped[str] = mapped_column(String(500))
    is_baseline: Mapped[bool] = mapped_column(Boolean, default=False)
    schedule: Mapped[str] = mapped_column(String(10), default="manual")  # manual | daily | weekly
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # External intelligence: official domain (default: host of base_url) + known name variants for entity resolution
    domain: Mapped[str | None] = mapped_column(String(200))
    aliases: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    # Custom watches: plain questions answered from every page as cited facts and diffed like a field
    watches: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    # Alert priorities (baseline company only): topic/competitor weights, keywords, delivery mode (ranking.py)
    priorities: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    __table_args__ = (Index("one_baseline", "is_baseline", unique=True, sqlite_where=text("is_baseline = 1"),
                            postgresql_where=text("is_baseline")),)


class Page(Base):
    __tablename__ = "pages"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(1000))
    kind: Mapped[str] = mapped_column(String(20), default="other")
    tracked: Mapped[bool] = mapped_column(Boolean, default=False)
    custom: Mapped[bool] = mapped_column(Boolean, default=False)
    discovered_via: Mapped[str | None] = mapped_column(String(20))
    # ingest.SourceType lane: web_page | sitemap_page (Playwright) | rss_changelog | ats_jobs (connector registry)
    source_type: Mapped[str] = mapped_column(String(20), default="web_page")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("company_id", "url"),)


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"))
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # manual | scheduled | retry | eval
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | done | failed
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    attempt: Mapped[int] = mapped_column(Integer, default=0)


class RunEvent(Base):
    __tablename__ = "run_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    level: Mapped[str] = mapped_column(String(10), default="info")
    page_id: Mapped[int | None] = mapped_column(Integer)
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class Snapshot(Base):
    __tablename__ = "snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    url: Mapped[str] = mapped_column(String(1000))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    status: Mapped[str] = mapped_column(String(30))
    source_type: Mapped[str] = mapped_column(String(20), default="web_page")  # lane that produced this snapshot
    collection_status: Mapped[str | None] = mapped_column(String(20))  # ingest.CollectionStatus
    reason: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(String(500))
    text: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    profile: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    confidence: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    model_id: Mapped[str | None] = mapped_column(String(100))
    embed_model_id: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(20))
    schema_version: Mapped[str | None] = mapped_column(String(20))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    rejections: Mapped[list] = mapped_column(JSON, default=list)
    screenshot_path: Mapped[str | None] = mapped_column(String(1000))
    elapsed_ms: Mapped[int | None] = mapped_column(Integer)
    previous_snapshot_id: Mapped[int | None] = mapped_column(Integer)
    sampling: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))  # temperature / seed / draw
    extraction_meta: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))  # latency_ms, tokens, repaired


class Change(Base):
    __tablename__ = "changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    old_snapshot_id: Mapped[int] = mapped_column(ForeignKey("snapshots.id", ondelete="CASCADE"))
    new_snapshot_id: Mapped[int] = mapped_column(ForeignKey("snapshots.id", ondelete="CASCADE"))
    field: Mapped[str] = mapped_column(String(40))
    change_type: Mapped[str] = mapped_column(String(30))
    item_key: Mapped[str] = mapped_column(String(500))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    old_evidence: Mapped[str | None] = mapped_column(Text)
    new_evidence: Mapped[str | None] = mapped_column(Text)
    similarity: Mapped[float | None] = mapped_column(Float)
    price_old: Mapped[float | None] = mapped_column(Float)
    price_new: Mapped[float | None] = mapped_column(Float)
    price_pct: Mapped[float | None] = mapped_column(Float)
    detail: Mapped[str | None] = mapped_column(Text)
    detection_mode: Mapped[str] = mapped_column(String(10), default="hybrid")
    confidence: Mapped[float | None] = mapped_column(Float)
    low_confidence: Mapped[bool] = mapped_column(Boolean, default=False)
    review_status: Mapped[str] = mapped_column(String(12), default="pending")  # pending|confirmed|rejected|auto
    priority: Mapped[str] = mapped_column(String(8), default="normal")  # normal | low (strategic Reworded)
    source_type: Mapped[str] = mapped_column(String(20), default="web_page")  # ingest.SourceType lane
    impact_severity: Mapped[str | None] = mapped_column(String(8))  # low | medium | high | critical
    confidence_score: Mapped[float | None] = mapped_column(Float)  # detection certainty x item confidence
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    # views matching change_detector.Change (snippets are the stored evidence excerpts)
    @property
    def before_snippet(self) -> str | None:
        return self.old_evidence

    @property
    def after_snippet(self) -> str | None:
        return self.new_evidence


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    change_id: Mapped[int] = mapped_column(ForeignKey("changes.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(10))  # confirm | reject | undo
    prev_status: Mapped[str] = mapped_column(String(12))
    new_status: Mapped[str] = mapped_column(String(12))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(String(500))


# ---- Tier 2 ------------------------------------------------------------------------------------
class Move(Base):
    """Strategic move (feature 9). Shown only when the rule/evidence gate passed (gate_passed)."""
    __tablename__ = "moves"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(30))
    significance: Mapped[str] = mapped_column(String(10))  # low | medium | high
    so_what: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(20))  # llm+gate | rules
    model_id: Mapped[str | None] = mapped_column(String(100))
    gate_passed: Mapped[bool] = mapped_column(Boolean, default=False)
    gate: Mapped[dict] = mapped_column(JSON, default=dict)  # checks + reasons
    # pending = pending human review: every generated move starts here; only a human confirms or rejects it
    review_status: Mapped[str] = mapped_column(String(12), default="pending")  # pending|confirmed|rejected
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    brief: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))  # decision brief cache (move_brief.py)


class MoveEvidence(Base):
    __tablename__ = "move_evidence"
    id: Mapped[int] = mapped_column(primary_key=True)
    move_id: Mapped[int] = mapped_column(ForeignKey("moves.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # change | external | profile
    ref_id: Mapped[int] = mapped_column(Integer)
    excerpt: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(1000))
    ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reliability: Mapped[float | None] = mapped_column(Float)


class VisualChange(Base):
    __tablename__ = "visual_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    old_snapshot_id: Mapped[int] = mapped_column(ForeignKey("snapshots.id", ondelete="CASCADE"))
    new_snapshot_id: Mapped[int] = mapped_column(ForeignKey("snapshots.id", ondelete="CASCADE"))
    changed_pct: Mapped[float] = mapped_column(Float)
    regions: Mapped[list] = mapped_column(JSON, default=list)  # [{x, y, w, h}] in new-screenshot pixels
    diff_path: Mapped[str | None] = mapped_column(String(1000))
    significant: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("old_snapshot_id", "new_snapshot_id"),)


class Battlecard(Base):
    __tablename__ = "battlecards"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    content: Mapped[dict] = mapped_column(JSON)  # {sections: {name: [{text, citations: [ref]}]}, evidence: {ref: {...}}}
    source: Mapped[str] = mapped_column(String(20))
    model_id: Mapped[str | None] = mapped_column(String(100))
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Briefing(Base):
    __tablename__ = "briefings"
    id: Mapped[int] = mapped_column(primary_key=True)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    content: Mapped[dict] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(20))
    model_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AlertRule(Base):
    __tablename__ = "alert_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(30))  # pricing_change | high_move | competitor | external_event
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    channels: Mapped[list] = mapped_column(JSON, default=lambda: ["in_app"])
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("alert_rules.id", ondelete="SET NULL"))
    company_id: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    ref_type: Mapped[str] = mapped_column(String(12))  # change | move | external
    ref_id: Mapped[int] = mapped_column(Integer)
    deliveries: Mapped[dict] = mapped_column(JSON, default=dict)  # channel -> sent | not_configured | error: ...
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # ranking.py: explainable score, its parts, and how it was delivered (immediate | digest | inbox)
    score: Mapped[float | None] = mapped_column(Float)
    score_parts: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    delivery: Mapped[str | None] = mapped_column(String(10))
    topic: Mapped[str | None] = mapped_column(String(24))
    dedupe_key: Mapped[str | None] = mapped_column(String(300))
    digest_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("rule_id", "ref_type", "ref_id"),)


class AlertFeedback(Base):
    """'Relevant' / 'not relevant + reason' on an alert; feeds ranking.feedback_factor per (company, topic)."""
    __tablename__ = "alert_feedback"
    id: Mapped[int] = mapped_column(primary_key=True)
    # company/topic are copied from the alert, so the learning survives clearing the inbox (alert_id -> NULL)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id", ondelete="SET NULL"), index=True)
    company_id: Mapped[int | None] = mapped_column(Integer, index=True)
    topic: Mapped[str] = mapped_column(String(24))
    relevant: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str | None] = mapped_column(String(20))  # ranking.FEEDBACK_REASONS
    note: Mapped[str | None] = mapped_column(String(500))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EvidenceChunk(Base):
    """Retrieval index for Ask RivalWatch (feature 16): one row per evidence excerpt."""
    __tablename__ = "evidence_index"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(Integer, index=True)
    source_type: Mapped[str] = mapped_column(String(12))  # snapshot | external
    source_id: Mapped[int] = mapped_column(Integer)
    field: Mapped[str | None] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(1000))
    ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    embedding: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    embed_model_id: Mapped[str | None] = mapped_column(String(100))
    key: Mapped[str] = mapped_column(String(64), unique=True)  # sha256(source_type, source_id, field, text)


class CompetitorSuggestion(Base):
    __tablename__ = "competitor_suggestions"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(500))
    reason: Mapped[str] = mapped_column(Text)
    similarity: Mapped[float | None] = mapped_column(Float)
    verification: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="suggested")  # suggested | approved | dismissed
    company_id: Mapped[int | None] = mapped_column(Integer)  # set when approved
    model_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("url"),)


# ---- External intelligence (feature 18) ---------------------------------------------------------
class ExternalItem(Base):
    __tablename__ = "external_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(20))  # gdelt | gnews | hn | reddit | github | wikidata | grounding
    kind: Mapped[str] = mapped_column(String(12))  # news | social | release | repo | fact
    url: Mapped[str] = mapped_column(String(1000))
    canonical_url: Mapped[str] = mapped_column(String(1000))
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    publisher: Mapped[str | None] = mapped_column(String(200))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    event_type: Mapped[str | None] = mapped_column(String(20))  # funding | leadership | launch | acquisition | ...
    sentiment: Mapped[float | None] = mapped_column(Float)
    reliability: Mapped[float] = mapped_column(Float)
    reliability_tier: Mapped[str] = mapped_column(String(12))
    resolution: Mapped[str] = mapped_column(String(10))  # matched | possible | discarded
    resolution_score: Mapped[float] = mapped_column(Float)
    resolution_reasons: Mapped[list] = mapped_column(JSON, default=list)
    cluster_id: Mapped[str | None] = mapped_column(String(64), index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)  # representative of its duplicate cluster
    also_reported_by: Mapped[list] = mapped_column(JSON, default=list)
    review_status: Mapped[str] = mapped_column(String(12), default="pending")  # pending|confirmed|rejected
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("company_id", "source", "url"),)


class CompanyFact(Base):
    __tablename__ = "company_facts"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(30))  # founded | hq | founders | employees | industry | parent | website
    value: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20))
    source_url: Mapped[str | None] = mapped_column(String(1000))
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution: Mapped[str] = mapped_column(String(10), default="matched")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("company_id", "key", "source"),)


class Coverage(Base):
    __tablename__ = "coverage"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(14))  # ok | needs_key | unavailable | error | capped | offline
    detail: Mapped[str | None] = mapped_column(Text)
    items: Mapped[int] = mapped_column(Integer, default=0)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("company_id", "source"),)


class GroundingUsage(Base):
    __tablename__ = "grounding_usage"
    month: Mapped[str] = mapped_column(String(7), primary_key=True)  # YYYY-MM
    calls: Mapped[int] = mapped_column(Integer, default=0)


def make_session_factory(db_url: str) -> sessionmaker[Session]:
    if db_url.startswith("sqlite:///"):
        from pathlib import Path

        Path(db_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    # Neon/Render hand out postgres:// or postgresql://; SQLAlchemy 2.1 maps those to psycopg v3, which isn't installed.
    db_url = re.sub(r"^postgres(ql)?(\+psycopg)?://", "postgresql+psycopg2://", db_url)
    if db_url.startswith("sqlite"):
        engine = create_engine(db_url, connect_args={"check_same_thread": False})
    else:  # hosted Postgres drops idle connections: test before use, recycle periodically
        engine = create_engine(db_url, pool_pre_ping=True, pool_recycle=300)
    if db_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _pragmas(conn, _):
            cur = conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=30000")  # runs, the Ask index sync and the UI write at the same time
            cur.close()
    Base.metadata.create_all(engine)
    _add_missing_columns(engine)
    return sessionmaker(engine, expire_on_commit=False)


def _add_missing_columns(engine) -> None:
    """Tiny forward-only migration: add columns introduced after a DB was created (no data rewrite)."""
    from sqlalchemy import inspect

    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have:
                    default = col.default.arg if col.default is not None and not callable(col.default.arg) else None
                    ddl = f"ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}"
                    if default is not None:
                        ddl += f" DEFAULT '{default}'" if isinstance(default, str) else f" DEFAULT {default}"
                    conn.execute(text(ddl))


def latest_profile_snapshot(s: Session, page_id: int, before_id: int | None = None) -> Snapshot | None:
    """Most recent snapshot that carries a profile (ok or unchanged)."""
    q = (select(Snapshot).where(Snapshot.page_id == page_id, Snapshot.profile.is_not(None),
                                Snapshot.status.in_(["ok", "unchanged"]))
         .order_by(Snapshot.id.desc()))
    if before_id:
        q = q.where(Snapshot.id < before_id)
    return s.scalars(q.limit(1)).first()
