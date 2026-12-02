"""Unified ingestion schema: every lane (web, feed, ATS, user snapshot) yields a RawDocument."""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class CollectionStatus(StrEnum):
    FETCHED = "fetched"
    ROBOTS_DISALLOWED = "robots_disallowed"
    HTTP_BLOCKED = "http_blocked"
    TIMEOUT = "timeout"
    PARSE_ERROR = "parse_error"


class SourceType(StrEnum):
    WEB_PAGE = "web_page"
    RSS_CHANGELOG = "rss_changelog"
    ATS_JOBS = "ats_jobs"
    SITEMAP_PAGE = "sitemap_page"
    USER_SNAPSHOT = "user_snapshot"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class RawDocument(BaseModel):
    id: str
    competitor_id: int | str
    source_type: SourceType
    source_url: str
    canonical_title: str = ""
    clean_markdown: str = ""
    raw_html_hash: str = ""  # hash of the raw payload (HTML, XML or JSON), "" when nothing was fetched
    collected_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    http_status: int = 0  # 0 = no HTTP response (robots block, timeout, user snapshot)
    status: CollectionStatus
    metadata: dict[str, Any] = Field(default_factory=dict)


def make_doc(competitor_id: int | str, source_type: SourceType, source_url: str, status: CollectionStatus, *,
             raw: str = "", title: str = "", markdown: str = "", http_status: int = 0,
             metadata: dict[str, Any] | None = None) -> RawDocument:
    raw_hash = sha256(raw) if raw else ""
    return RawDocument(
        id=sha256(f"{competitor_id}|{source_type}|{source_url}|{raw_hash}")[:32], competitor_id=competitor_id,
        source_type=source_type, source_url=source_url, canonical_title=title, clean_markdown=markdown,
        raw_html_hash=raw_hash, http_status=http_status, status=status, metadata=metadata or {})


class DiscoveredSource(BaseModel):
    source_type: SourceType
    url: str
    kind: str  # pricing | features | security | enterprise | docs | changelog | feed | greenhouse | lever | ashby
    evidence: str  # how we know (sitemap entry, 200 + feed markup, ...)


class DiscoveryReport(BaseModel):
    domain: str
    user_agent: str
    robots_status: str  # found | missing | unreachable
    sitemaps_checked: list[str] = Field(default_factory=list)
    sources: list[DiscoveredSource] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)  # probes not made, with the reason (robots, errors)
