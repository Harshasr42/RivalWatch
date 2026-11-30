# RivalWatch — AI competitive-intelligence platform (final-year mini project)
Authors: Gunashreya S Budihal, Harsha S R, Jeevan Kumar H N — Dept. of CSE, Global Academy of Technology, Bengaluru. Guide: Prof. Ravi Babu.

## Vision
A real, unique, genuinely useful product a startup would want. It answers, with evidence:
1. WHAT changed about my competitors (website + public sources)?
2. WHY does it matter (strategic moves with significance)?
3. WHAT should I do (gaps vs my company, battlecards, briefings)?
Principles: every claim traceable to a source excerpt; schema-validated AI output; the LLM is the only non-deterministic step; human confirm/reject; assistive not autonomous; ethical collection (public pages only, robots.txt respected, polite delays, clear user-agent, no login/personal data, never scrape sites whose terms forbid it — Google SERPs, LinkedIn, G2, Glassdoor, Crunchbase).
UI quality bar: astonishing, studio-quality, original — never an AI template (no purple gradients, identical card grids, default shadcn look, stock icon rows, emoji icons).

## Foundation (from the paper — implement faithfully)
Layers, each only talking to the adjacent one: Acquisition (Playwright collector + BeautifulSoup cleaner) → Data (SQLite snapshot store) → Intelligence (Gemini extractor + Pydantic validator + change detector) → Presentation (Next.js dashboard; replaces the paper's Streamlit).
Profile schema, each item WITH its evidence excerpt: value proposition, target market, product features, pricing tiers (name, price, currency, period, included items). Absent fields stay EMPTY, never inferred.
Algorithm per page: collect (failure → persist collection_failure with reason; never treat as empty) → clean → SHA-256 hash → same as previous → persist unchanged, skip model → extract with schema + evidence → validate, retry up to n (default 2) → still invalid → extraction_failure → snapshot (url, time, text, hash, profile, model id, prompt/schema version) → compare with previous → persist → human review. Also statuses: robots_blocked.
Change types: Added, Removed, Modified, Reworded (same meaning, via semantic layer), No meaningful change (formatting/ordering). Every change links to evidence in both snapshots; numeric prices show old → new and %.

## Features
### Tier 1 — Core
1. Competitors + ONE "my company" baseline profile.
2. Multi-page monitoring: auto-discover home, pricing, features, changelog/blog, careers via sitemap/nav; tick which to track; custom URLs.
3. Robust pipeline (timeouts, JS-heavy pages, failures never crash a run).
4. Hybrid change detection: rule-based diff + Gemini-embedding semantic layer (Reworded vs Modified, similarity shown).
5. Confidence per field (0–1): evidence presence, exact excerpt match in page text, validator retries, model self-rating; low confidence flagged.
6. Review queue: confirm/reject with keyboard shortcuts + undo.
7. Scheduled monitoring (manual/daily/weekly, APScheduler, retry/backoff) + run log.
8. Evidence viewer: exact excerpt highlighted in cleaned text, with URL + timestamp.
### Tier 2 — Unique
9. Strategic move detection: pricing move, repositioning, product launch, feature removal, market expansion, hiring signal, funding/leadership event — significance low/medium/high, one-line "so what", linked evidence. LLM proposes; rules + evidence gate; weak evidence → not shown.
10. Positioning vs my company: feature matrix, pricing ladder chart, "they have / you don't" and "only you" lists, target-market overlap.
11. Battlecards per competitor (targets, strengths, weaknesses, pricing, recent moves, how to win) — every line cited; editable; PDF export.
12. Visual change detection: full-page screenshots per snapshot, pixel diff with highlighted regions, before/after slider.
13. Hiring signals from careers pages: roles, departments, counts over time, trends.
14. Weekly AI briefing citing evidence; exportable.
15. Alerts: rules (any pricing change, high-significance moves, competitor X) → in-app + Telegram bot (optional TELEGRAM_BOT_TOKEN/CHAT_ID) + optional SMTP email; in-app always works.
16. Ask RivalWatch: retrieval chat over stored evidence (embeddings in SQLite); answers ONLY from evidence with citations (snapshot/source + excerpt + date); says "I don't have evidence for that" otherwise.
17. Competitor discovery from my company's site (LLM + profile similarity), each with a reason; I approve before monitoring.
18. External intelligence (pluggable connectors, each optional, graceful when unavailable):
   - Google Search ONLY via Gemini "Grounding with Google Search" (official; never scrape google.com) — funding, acquisitions, leadership, launches, partnerships, reputation. Enabled when GROUNDING_ENABLED=true (needs billing on the Gemini project); track monthly usage and stop before the free allowance runs out.
   - Free: GDELT news API + Google News RSS per company; Wikipedia/Wikidata (founded, HQ, founders, employees, industry, parent); GitHub API (repos, releases, star growth); Hacker News Algolia API; Reddit official API (mentions + simple sentiment; optional keys).
   - Entity resolution (match domain, name variants, industry; discard ambiguous; "possible match — confirm?" for borderline). Source-reliability score (official > major news > blogs > forums/social). Deduplicate stories across sources. Cache; respect rate limits.
   - External evidence feeds moves, timeline, battlecards, briefings, alerts, Ask — always cited and reviewable.
   - "Company 360" tab: facts card, news timeline, funding/leadership events, tech activity, sentiment, coverage meter (sources checked/when/unavailable).

## Tech stack
- backend/: Python 3.11+, FastAPI, Playwright (Chromium), BeautifulSoup4 + lxml, Pydantic v2, SQLAlchemy + SQLite (Postgres-ready), google-genai SDK with structured output (current fast Gemini model + embedding model; store exact ids), APScheduler, screenshot pixel diff, PDF export, httpx, pytest, SSE for live progress.
- frontend/: Next.js latest (App Router, TS, Tailwind), shadcn, React Bits (registry "@react-bits": "https://reactbits.dev/r/{name}.json"), gsap + @gsap/react, lenis, Recharts or visx.
- One command starts everything on Windows.
- .env (gitignored) + .env.example: GEMINI_API_KEY, MODEL_ID, EMBED_MODEL_ID, RETRY_LIMIT, TIMEOUT, REQUEST_DELAY, GROUNDING_ENABLED, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, SMTP_*, REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, GITHUB_TOKEN.
- Missing key → that feature shows a setup hint, never breaks.

## Evaluation (honest numbers for the paper)
Local fixture sites: fictional SaaS competitors (home, pricing, features, changelog, careers) in BEFORE/AFTER versions with SEEDED changes (price change, added feature, removed claim, new tier, repositioned value prop, new roles, visual-only change) + unchanged, formatting-only and reworded variants that must NOT count; JS-rendered pages, a failing page, a robots-disallowed page; mock connector responses incl. ambiguous names and duplicate stories. Hand-written ground truth.
Measure: pages rendered/attempted; validator rejections of malformed outputs; extraction P/R/F1 per field (F1 = 2PR/(P+R); documented matching rules); change detection detected/missed/false alarms — rule-only vs hybrid; move-classification accuracy; confidence calibration; entity-resolution accuracy; duplicate removal; mean time per page; model calls saved by hashing. Save evaluation/results.json + RESULTS.md; show in UI. Module-level vs end-to-end reported separately. Never fabricate numbers; tests not executed don't count.

## Skills to use (invoke for real; report each one used)
taste-skill, designlang:extract, impeccable (critique/audit/polish), GSAP skills, transitions-dev + transitions-polish, React Bits, playwright-cli.

## Sprints
1. Foundation, Tier 1 backend, evaluation harness.
2. Tier 2 + external intelligence backend, demo workspace.
3. Art direction, full UI, motion.
4. Impeccable, Playwright QA loop, docs for paper + viva, deliver.
