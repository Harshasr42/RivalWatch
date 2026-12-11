"""Bridge: ingestion RawDocument (any SourceType lane) -> extraction -> hybrid diff, alongside the RawPage pipeline.

* Non-FETCHED documents are never extracted or diffed; the collection status is the result.
* ATS_JOBS documents carry structured roles (connector metadata), so their profile is built deterministically:
  no model call, and each role's evidence is its own line of clean_markdown (verbatim by construction).
* Every other lane goes through extractor.extract on clean_markdown (same prompt, validator and retries).
* Diffing short-circuits on identical cleaned text (formatting-only edits), like the page pipeline's hash check.
"""
from __future__ import annotations

from .change_detector import NO_CHANGE, Change, ChangeDetector
from .cleaner import clean
from .collector import RawPage
from .errors import Err, Ok, Result
from .extractor import Extraction, extract
from .ingest.models import CollectionStatus, RawDocument, SourceType, make_doc, sha256
from .llm_client import LLM
from .schema import Profile, Role

LANE_KIND = {SourceType.RSS_CHANGELOG: "changelog", SourceType.ATS_JOBS: "careers"}


def from_raw_page(raw: RawPage, competitor_id: int | str) -> RawDocument:
    """A RawPage (Playwright collector) as a WEB_PAGE RawDocument, cleaned exactly as the pipeline cleans it."""
    page = clean(raw.html)
    status = CollectionStatus.FETCHED if page.text.strip() else CollectionStatus.PARSE_ERROR
    doc = make_doc(competitor_id, SourceType.WEB_PAGE, raw.final_url or raw.url, status, raw=raw.html,
                   title=page.title, markdown=page.text, http_status=raw.http_status,
                   metadata={"screenshot_path": raw.screenshot_path} if raw.screenshot_path else None)
    doc.collected_at = raw.fetched_at
    return doc


def ats_profile(doc: RawDocument) -> Profile:
    roles = []
    for j in doc.metadata.get("roles") or []:
        line = f"{j['title']} | {j.get('department') or 'n/a'} | {j.get('seniority') or 'mid'} | {j.get('location') or 'n/a'}"
        roles.append(Role(title=j["title"], department=j.get("department") or None, location=j.get("location") or None,
                          evidence=line if line in doc.clean_markdown else j["title"], self_confidence=1.0))
    return Profile(open_roles=roles)


def extract_document(doc: RawDocument, llm: LLM | None, kind: str | None = None, retry_limit: int = 2,
                     watches: list[str] | None = None) -> Extraction:
    if doc.status != CollectionStatus.FETCHED:
        reason = doc.metadata.get("reason") or ""
        return Extraction(None, 0, error=f"not extracted: {doc.status.value}{': ' + reason if reason else ''}")
    if doc.source_type == SourceType.ATS_JOBS and "roles" in doc.metadata:
        return Extraction(ats_profile(doc), 0, model_id="deterministic:ats", meta={"latency_ms": 0, "total_tokens": 0})
    if not doc.clean_markdown.strip():
        return Extraction(None, 0, error="not extracted: document has no text")
    if llm is None:
        return Extraction(None, 0, error="GEMINI_API_KEY not set - add it to .env to enable extraction")
    kind = kind or doc.metadata.get("kind") or LANE_KIND.get(doc.source_type, "other")
    return extract(doc.clean_markdown, doc.source_url, kind, llm, retry_limit, watches or [])


def diff_documents(old: RawDocument, old_profile: Profile, new: RawDocument, new_profile: Profile,
                   detector: ChangeDetector, item_conf: dict[tuple[str, str], float] | None = None
                   ) -> Result[list[Change]]:
    if old.competitor_id != new.competitor_id or old.source_type != new.source_type:
        return Err("not_comparable", "documents belong to different competitors or source lanes")
    bad = next((d for d in (old, new) if d.status != CollectionStatus.FETCHED), None)
    if bad is not None:
        return Err("not_comparable", f"document {bad.id} was not fetched ({bad.status.value})")
    if sha256(old.clean_markdown) == sha256(new.clean_markdown):
        same = Change("*", NO_CHANGE, "*", detail="identical cleaned text (sha256); model not called")
        return Ok(detector.annotate([same], new.source_type))
    return Ok(detector.detect(old_profile, new_profile, new.source_type, item_conf))
