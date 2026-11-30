# RivalWatch — Sprint Log

## Sprint 1 — Foundation, Tier 1 backend, evaluation harness

### Phase 1 — Tools + repo init
**Done**
- Tool check: ✅ Node 22.23.5 · ✅ Python 3.13 (venv; 3.15 also installed but skipped for wheel compatibility) · ✅ gh 2.106 · ✅ git 2.56 · ✅ playwright-cli 0.1.25 · ✅ skills installed: taste-skill, designlang, impeccable, gsap-*, transitions-dev, transitions-polish, playwright-cli. Nothing needed installing.
- `PROJECT_BRIEF.md` (verbatim), `.gitignore`, `.env.example`, git init.

**Decisions**
- Binding evaluation rules from the user (apply to all sprints):
  1. FakeLLM results are never reported as extraction accuracy; results.json records provider; only real-Gemini runs count for the paper.
  2. ground_truth.json is human-reviewable (one entry per page) + `evaluation/GROUND_TRUTH_REVIEW.md` sign-off checklist.
  3. Fixtures split into tuning vs held-out; thresholds/weights tuned on tuning only; metrics reported on held-out; chosen params recorded in results.json.
  4. Gemini rate limits: backoff on 429/503, MAX_RPM limiter, on-disk cache by content hash for extraction + embeddings.

**Skills invoked**: none yet.

### Phase 2 — Scaffold
**Done**
- `backend/`: Python 3.13 venv, `requirements.txt`, `pyproject.toml` (editable install, pytest + ruff config), Chromium installed for Playwright.
  Versions in use: fastapi 0.165, playwright 1.65, google-genai 3.6, pydantic 2.14, SQLAlchemy 2.1, APScheduler 3.11.
- `frontend/`: Next.js 16.4 (App Router, TS, Tailwind 4), shadcn init, React Bits registry in `components.json`,
  gsap + @gsap/react + lenis + recharts.
- `start.cmd` / `start.ps1`: one command starts uvicorn on :8000 and next dev on :3000, and bootstraps the venv and node_modules on first run.

**Decisions**
- Playwright uses the sync API inside worker threads (the run thread, APScheduler threads). That keeps it independent of uvicorn's
  event loop on Windows. uvicorn runs without `--reload` for the same reason.

### Phase 3 — Tier 1 backend (features 1–8)
**Done**: `backend/rivalwatch/`, one module per layer:
- Acquisition: `collector.py` (robots.txt cache, per-host polite delay, clear UA, timeout, JS settle, full-page screenshot,
  typed `Ok | Err`), `discovery.py` (sitemap + nav, same-origin, robots-aware), `cleaner.py` (stable text, SHA-256).
- Data: `store.py`. Tables: companies (DB-enforced single baseline), pages, runs, run_events, snapshots (url, time, text, hash,
  profile, confidence, model id, embed model id, prompt/schema version, attempts, rejections, screenshot), changes, reviews
  (append-only, undo), settings.
- Intelligence: `schema.py` (evidence on every item; absent fields stay empty), `llm_client.py` (Gemini with MAX_RPM limiter,
  backoff on 429/5xx with Retry-After, disk cache keyed by content hash; FakeLLM test double), `extractor.py` (structured output,
  retries with validator feedback), `validator.py` (rejection rules R1–R4), `confidence.py`, `change_detector.py` (rule + semantic).
- `pipeline.py` (the paper's algorithm; never raises out of a run), `scheduler.py` (daily/weekly + retry with exponential backoff),
  `api.py` (companies, discover, pages, runs + SSE, run log, snapshots, screenshot, evidence spans, diffs, changes, review/undo,
  settings + feature hints, CSV/JSON exports, evaluation).

**Decisions**
- The profile schema adds `open_roles` (careers pages). It's needed to detect the seeded "new roles" change, and it feeds
  hiring signals (feature 13) in Sprint 2.
- Two items count as the same if their normalised value OR their normalised evidence matches. So paraphrase drift from the LLM
  on unchanged source text doesn't become a change.
- A Reworded change is stored with `review_status=auto` and kept out of the review queue. Added / Removed / Modified changes are `pending`.
- If the semantic layer fails (no key, 429), that comparison falls back to rule-only and the fallback is logged. It never crashes.

### Phase 4 — Evaluation harness + tests
**Done**
- `evaluation/fixtures/`: 3 fictional SaaS sites. Tuning split: Ledgerly. Held-out split: Stackpulse and Quillbase. Each site has
  home / pricing / features / changelog / careers in before and after versions. Seeded changes: price change, added feature,
  removed claim, new tier, repositioned value prop, new roles. Traps: unchanged, formatting-only, ordering-only, visual-only and
  reworded pages. Also 3 JS-rendered pages, 2 HTTP-500 pages, 1 page slower than the timeout, 2 robots-disallowed pages, and a cookie banner.
- `fixture_server.py`: one origin per site (its own robots.txt and sitemap), with a switchable version.
- `ground_truth.json`: hand-written, one entry per page. `GROUND_TRUTH_REVIEW.md` is the team sign-off checklist.
- `evaluate.py`: `--tune` (tuning split only, writes `tuned_params.json`) and the default held-out run (writes `results.json` + `RESULTS.md`).
  A fake provider writes `results.smoke.json` with `not_for_paper=true`. Matching rules M1–M6 are documented in `gt.py`.
- `backend/tests/`: 36 tests (per module, API flow, scheduler and store, end-to-end algorithm on fixtures). All passing.
- Fake-provider smoke run of the harness passed. Its output is marked `not_for_paper`; no paper numbers exist yet.
- `frontend/app/page.tsx`: temporary console (companies, discover/track, run with live SSE log, review queue with j/k/c/r/u/e
  keys, evidence highlight). `npm run build` passes.

**Left (blocked on GEMINI_API_KEY in .env)**
- Confirm the exact Gemini model ids via models.list.
- Run `evaluate --tune`, then the held-out `evaluate`, to produce results.json and RESULTS.md.
- Run one real public pricing page.
- Verify the temp UI with playwright-cli.
- Team sign-off on GROUND_TRUTH_REVIEW.md before the numbers go into the paper.
