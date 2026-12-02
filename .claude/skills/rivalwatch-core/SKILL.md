---
name: rivalwatch-core
description: Core architectural rules for RivalWatch (competitor monitoring: Playwright/BeautifulSoup collection, Gemini/Pydantic extraction, Next.js UI). Use when touching collection, ingestion connectors, discovery, moves/battlecards, or evaluation.
---

# RivalWatch core rules

## 1. Polite collection, no evasion
- Always honour `robots.txt` and rate limits. Reuse `RobotsPolicy` and `PoliteDelay` in `backend/rivalwatch/collector.py`.
- Only rules for RivalWatch's own user-agent (`RobotsPolicy.user_agent`, `RivalWatchBot/...`) and `*` apply. Never read or conflate rules for other bots (`GPTBot`, `CCBot`, ...) as ours.
- robots.txt unreachable or 5xx means treat as disallowed. 4xx means no robots file, so allowed.
- Never add block-bypass or evasion: no UA spoofing, proxy rotation, CAPTCHA solving, or retry-around-403/429. A block is a result (`HTTP_BLOCKED`), not an obstacle.

## 2. One ingestion schema
- Every lane (web page, RSS/changelog, ATS jobs, sitemap page, user snapshot) normalises into `RawDocument` (`backend/rivalwatch/ingest/models.py`): `id, competitor_id, source_type, source_url, canonical_title, clean_markdown, raw_html_hash, collected_at, http_status, status, metadata`.
- Connectors never raise for expected failures. They return a document whose `status` is a `CollectionStatus` (`FETCHED`, `ROBOTS_DISALLOWED`, `HTTP_BLOCKED`, `TIMEOUT`, `PARSE_ERROR`).
- New lanes implement the `Connector` protocol (`ingest/base.py`), register in `ConnectorRegistry`, and reuse `ingest/clean.py` and `ingest/net.polite_get`.

## 3. Evidence Gate on strategic output
- Every Move and battlecard claim must cite verified change records (`ChangeEvent`, currently `Change`/`MoveEvidence` in `store.py`; evidence pool in `evidence.py`) with snapshot timestamps. Uncited claims are dropped.
- New strategic output defaults to `pending_human_review`; a human promotes it.

## 4. Blind evaluation set is immutable and offline
- `evaluation/fixtures/blind/` and its ground truth are frozen by `evaluation/freeze.py` (`MANIFEST.sha256`). Never edit, regenerate, inspect-to-tune, or add network calls to it. Run `python -m evaluation.freeze` to verify.
- The evaluation path uses fixture servers and mocks only. FakeLLM never counts toward reported numbers. Paper numbers come from the blind split only.

## Commands (from `backend/`)
- Tests: `.venv\Scripts\python -m pytest -q`. Lint: `.venv\Scripts\python -m ruff check .`. There is no mypy config.
- Tests use `httpx.MockTransport` and inline fixtures; no live network.
