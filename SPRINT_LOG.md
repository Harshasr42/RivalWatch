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

### Phase 5 — Real-Gemini evaluation + checkpoint runs (2026-11-30)
**Done**
- Models: `gemini-2.5-flash` returns 404 ("no longer available to new users"). Every full flash model from 3.5 to 3.8 was returning 503
  (high demand) during the session, so we used **`gemini-3.5-flash-lite`** plus **`gemini-embedding-2`**. The exact ids are stored per snapshot.
- Fixes found by real runs:
  - `gemini-embedding-2` merges a bare list of strings into one embedding, so each text is now sent as its own Content,
    with a count check.
  - Retries now log what they're doing, and each call has a 60 s HTTP timeout.
  - `serve_fixtures` keeps running in the background on Windows, where the NUL stdin reports itself as a TTY.
- `--tune` on Ledgerly: reworded threshold **0.84**, pair threshold **0.70** (hybrid F1 1.0 on tuning).
  Confidence weights could NOT be tuned: all 32 tuning items were correct (one label class), so the documented defaults were kept.
- Held-out results (`evaluation/results.json`, `RESULTS.md`):
  - Validator: 11/11 malformed outputs rejected, 0/3 valid ones rejected. Hash stability 12/12. Discovery F1 1.0.
  - Collection: 20/26 fetches rendered; the other 6 are the 4 deliberately failing fetches and 2 robots-blocked ones. Status correct 26/26. JS pages 4/4.
  - Extraction micro P 1.0, R 0.978, F1 0.989. Two features were missed.
  - End-to-end change detection: rule-only found 12, missed 0, raised 4 false alarms (F1 0.857); hybrid found 10, missed 2,
    raised 1 false alarm (F1 0.870).
  - Hashing saved 14 of 30 model calls. Mean time per page is 6.3 s with a model call and 1.3 s on a hash skip.
  - Calibration: ECE 0 is degenerate, because every item was correct.
- Real page **https://cal.com/pricing**: ok on the first attempt. 4 tiers (Individuals free; Teams $12 and Organizations $28 per user
  per month, billed yearly; Enterprise custom), 32 features, all 37 evidence excerpts found verbatim. 26 s including the polite delay and screenshot.
- Temporary UI checked with playwright-cli on Stackpulse fixtures:
  - add company, discover (5 kinds), tick pages, add a custom robots-blocked URL;
  - live SSE run log; after-version run produced 8 evidence-linked changes in the review queue;
  - keyboard j/k/c/u worked (confirm then undo: 8 → 7 → 8); evidence highlight showed URL + timestamp; 0 console errors.

**Findings to decide on (not fixed: they surfaced on held-out data)**
1. Hybrid pairs unrelated job titles as "Modified" (Developer Advocate → Machine Learning Engineer, similarity 0.75).
   Candidate fix: roles are identity items, so Added/Removed only, never paired.
2. A repositioned value prop can look "Reworded": in the live app run, Stackpulse's VP change scored 0.8801 and was auto-hidden.
   Candidate fix: never auto-hide single-field changes (value_proposition, target_market); queue Reworded ones at low priority instead.
3. The app uses the config default 0.88 instead of `tuned_params.json`. Candidate fix: load the tuned params at startup.
4. The fixtures are too easy for calibration: extraction is near-perfect, so ECE is meaningless. Candidate fix: add harder or noisier
   fixtures to tuning (Sprint 2).

**Skills invoked (Sprint 1)**: playwright-cli (UI check). The impeccable design hook ran automatically; its fixture findings
were suppressed per file.

### Phase 6 — Checkpoint decisions applied (user approved Sprint 1 on 2026-11-30)
**Decisions (user)** and how each was applied:
1. Open roles are Added/Removed only, never paired (`change_detector._items(pair=False)`).
2. Value proposition and target market are never auto-hidden. A Reworded verdict on them goes to the review queue as
   `pending` with `priority=low`, and the similarity is shown (`change_detector.review_routing`, new `changes.priority`
   column with a forward-only migration in `store._add_missing_columns`). The queue sorts normal before low; the temp UI shows a "low priority" badge.
3. `evaluation/tuned_params.json` loads at startup (`config.load_tuned_params`). If it's missing, unreadable, or not from
   gemini, the app logs a warning and uses the config defaults. `/settings` shows the source. DB overrides still apply on top.
4. The current held-out set is relabelled **"development set (not blind)"** in results.json and RESULTS.md, with the reason.
   Final paper numbers come only from a NEW blind set built in Sprint 2.
- The design hook now ignores `evaluation/fixtures/**` (user approved) and stays active everywhere else.
- RESULTS.md records why gemini-3.5-flash-lite + gemini-embedding-2 were used. Switching models is one command:
  `backend\.venv\Scripts\python -m evaluation.evaluate --model <id> --embed-model <id>` (add `--tune` first to re-tune).
- RESULTS.md has a "Findings for the Discussion section" (F1–F5), generated by `evaluation/report.py`:
  F1 hybrid vs rule trade-off + never auto-hide strategic fields; F2 identity items not paired; F3 dev set not blind;
  F4 fixtures too easy for calibration; F5 LLM run-to-run variance.
- Hybrid recall that counts the low-priority queue is now reported (`recall_including_low_priority_queue`).
- Tests: 40 passing. New `tests/test_sprint1_decisions.py` covers roles, routing, the tuned-params loader and the migration.

**New finding (F5): run-to-run variance + a caching bug, fixed**
- The fixture server used OS-assigned ports and the URL is part of the prompt, so every evaluation run missed the cache and
  drew a fresh LLM answer. Evaluation now uses fixed ports 8201–8203. Verified: a second run made 0 API calls and gave identical numbers.
- Three draws on the dev set gave hybrid end-to-end results of 10/2/1 (F1 0.870, old detector), 12/0/10 (F1 0.706) and
  12/0/0 (F1 1.000). In the bad draw the model copied every Quillbase plan item into `features`.
  The committed results.json is the latest draw (frozen in the cache). It is not a mean.

**Development-set numbers as committed** (latest draw, after the decisions; NOT paper numbers):
- Detector on ground-truth profiles: rule-only F1 0.857 (4 false alarms) vs hybrid F1 0.957 (0 false alarms).
- End to end: rule-only found 12, missed 0, raised 4 false alarms (F1 0.857); hybrid found 12, missed 0, raised 0 (F1 1.000).
- Extraction F1 1.000. Hashing saved 14 of 30 calls. Validator 11/11 + 0/3. Statuses 26/26. JS pages 4/4.

### Sprint 2 — carry-over plan (from the checkpoint)
1. **Fresh blind held-out set:** one or two NEW fictional sites, written and frozen before any tuning and never inspected during
   development. Harder cases: ambiguous wording, prices in running text, usage-based pricing, feature lists in tables,
   near-duplicate roles, subtle value-prop shifts, low-quality/noisy pages. Its ground truth goes through GROUND_TRUTH_REVIEW.md too.
   Final paper numbers are reported ONLY on this set.
2. **Harder tuning pages**, so the tuning split has wrong items and the confidence weights + calibration (ECE, Brier) can actually be measured.
3. **Repeated draws:** k≥3 independent extraction draws per evaluation (draw index in the cache key), reported as mean ± range (F5).
4. Consider a prompt/validator rule against copying pricing-plan items into `features`. Design and tune it on tuning pages only.
5. Re-run on `gemini-3.8-flash` if it's available (`--model`).
6. Then Tier 2 + external intelligence backend + demo workspace, as in PROJECT_BRIEF.md.

**Left (team)**
- Sign off GROUND_TRUTH_REVIEW.md before any number goes into the paper.

## Sprint 2 — Tier 2, external intelligence, demo workspace (2026-12-01)

**Commits**: 510cc80 blind set frozen · a5d714b variance controls/R5/harness · dc03cc9 Tier 2 + external · demo + eval commit · blind results commit.

**Done**
- Blind set (tallyforge, brightdock; 13 GT pages, moves GT, connector mocks) frozen by `fixtures/blind/MANIFEST.sha256` BEFORE any Sprint 2 tuning; `evaluate --split blind` refuses to run if it changed. Run once, last.
- Variance controls: temperature 0, seed 42 (accepted by gemini-3.5-flash-lite), draw index in every cache key, k=3 draws reported as mean (min–max). Validator R5 (plan items in features; one excerpt reused across field groups). Prompt p2.
- Re-tune on tuning split (with 2 new hard pages): thresholds 0.84/0.70; weights evidence .1 / match .1 / retry .3 / self .5 (grid now keeps every weight >= 0.1).
- Features 9–17 and 18 (modules, routes, tests), workspace switch, demo workspace (Rotaly + 4 fictional competitors, 13 weeks, offline), eval for moves/hiring/visual/ER/dedupe.
- Tests: 77 passing (unit + e2e + offline demo with network blocked).

**Decisions**: grounding stays off (needs billing; capped at 300 calls/month, tested on mocks); real baseline = Rallly as a labelled stand-in; dev-set tuning wasn't touched after the blind run.

**Findings (not fixed)**
- F-a: the cleaner keeps source line breaks inside a paragraph, so the blind formatting-only changelog (brightdock) hashes differently (hash stability 8/9) and costs one model call. Known before the freeze; left as a finding.
- F-b: with temperature 0 + seed 42 the 3 draws were identical, so the range measures serving nondeterminism only (zero here), not robustness.
- F-c: unconstrained weight tuning collapsed to retry = 1.0; constrained grid used.
- F-d: gemini-3.8-flash still 503 on 2026-12-01.
- F-e: the same author wrote ER rules and the blind connector mocks, so blind ER 1.0 is weak evidence.
- F-f: LLM+gate moves recall 0.80 (blind) / 0.78 (dev) vs rule engine 1.0: the LLM skips some hiring/removal moves. Rules fallback is the stronger proposer on these fixtures.
- F-g: real run: Wikidata 403 and GDELT 429 (rate limit). Wikidata fixed after approval, see below.

**Connectors**: gnews, hn, github active (github works without a token); gdelt active but rate-limited; wikidata active once CONTACT_EMAIL is set (live re-test OK); reddit needs REDDIT_CLIENT_ID/SECRET; grounding needs billing + GROUNDING_ENABLED.

**Skills invoked (Sprint 2)**: none (backend-only sprint). The impeccable design hook ran automatically.

### Sprint 2 checkpoint approved (2026-12-02) - follow-ups applied
1. Blind freeze kept as is (`evaluation.freeze` verifies; results.json untouched). The cleaner line-break limitation is documented in RESULTS.md (F10).
2. `CONTACT_EMAIL` (in .env, never committed) is appended to the User-Agent for *.wikidata.org / *.wikipedia.org ONLY (unit-tested: not sent to any other host). Live Wikidata re-test: OK (Cal.com entity + official website). GDELT 429 is a rate limit, retried by cache/backoff.
3. Discussion in RESULTS.md now carries F6 zero range, F7 weak entity-resolution evidence, F8 rules beat LLM on moves, F9 constrained weights, F10 cleaner limitation. They live in `evaluation/report.py`, so regenerating keeps them.
Sprint 3 (art direction, full UI, motion) starts in a new session.

## Sprint 3 — Art direction, full UI, motion (2026-12-02)

### Part A — Art direction (checkpoint: waiting for user OK)
**Done**
- Concept **"Signal Room"**: an intelligence console with moves shown as signals (radar, signal strength) and evidence as highlighted dossier clippings. See `DESIGN.md`.
- taste-skill dealt palette `green-black-bone` + pairing Schibsted Grotesk / JetBrains Mono. IBM Plex Sans was added for dense UI. Light theme derived, then warmed (cream/sand neutrals, warm near-black ink) on user request. Every text pair was checked AA by script.
- designlang:extract on posthog.com, for density only (type ladder, 4px rhythm, mono for data). No brand, colour or copy reused.
- Tokens in `frontend/app/globals.css` (Tailwind 4 `@theme`, `data-theme` dark/light, shadcn bridge, motion tokens, reduced-motion kill switch).
- Fonts self-hosted (OFL, `frontend/app/fonts/`). Original logo (`public/brand/`, wordmark outlined to paths; simplified favicon ≤32px), `app/icon.svg`, `app/opengraph-image.png`.
- Signature components in `components/rw/`: Radar, SignalStrength, EvidenceClipping, ChangeTag (glyph + colour), Confidence, PriceDelta, Coverage, ThemeToggle.
- `/design-board` route + screenshots (dark, light, mobile-dark). Checked with playwright-cli: no horizontal overflow at 390 (logo and ticker overflow fixed) and 0 console errors.
- Known: 2 lint errors remain in the temporary Sprint-1 console `app/page.tsx`, which Part B replaces.

**Skills invoked (so far)**: taste-skill (design-taste-frontend), designlang:extract, playwright-cli.

### Part A checkpoint: approved by the user (2026-12-02), with one change: a warmer light theme (applied, AA re-checked).

### Part B — Full UI (wired to the real API; Demo + Real workspaces)
**Backend additions (tested)**
- Structured run events: every pipeline log carries `step` (collect, clean, hash, extract, validate, snapshot, compare, persist, intelligence, run).
  New events were added for clean, hash, extract, validate, snapshot, and compare on a first snapshot. `tests/test_run_steps.py` checks the paper's order, that failing pages never reach the model, and that a hash match skips extract.
- `GET /preview`: a read-only demo sample for the landing page (works whichever workspace is active). Tested in `test_demo_workspace.py`.
- The demo workspace was re-seeded offline (80 replay hits, 0 misses), so recorded runs carry step events.
- Demo "Run now" is offline. It opens a **paced replay of a recorded run log** labelled as such ("nothing is simulated"). Real runs stream live over SSE.
  Verified on the Stackpulse fixture: 6 pages; 5 hash-skipped; 1 robots_blocked (collect ✕ → snapshot → persist); 5 model calls saved.

**Decisions**
- Each route is a thin server `page.tsx` that wraps a client `view.tsx` in `<Suspense>`, as `cacheComponents` requires for `useParams` / `useSearchParams` / `usePathname`.
- Data comes from a typed `Result` client (`lib/api.ts`) and a small `useResource` hook. There is no state library.
- Charts follow the dataviz skill: a separate validated chart palette, a table view on every chart, one axis.
- The landing page shows real demo output (Shiftwell Pro $4 → $5, the recorded move so-what, battlecard lines), not invented examples.

**Feature → where it lives in the UI**
| # | Feature | UI |
|---|---|---|
| 1 | Competitors + baseline | Competitors: add (my-company toggle), list, delete |
| 2 | Multi-page monitoring, auto-discovery, custom URLs | Add company → pages step; Competitor → Tracked pages (auto-discover, tick, add URL) |
| 3 | Robust pipeline | Live run: failure branches drawn per page; Runs log |
| 4 | Hybrid change detection | History & diff: Hybrid / Rule toggle, Reworded similarity |
| 5 | Confidence per field | Competitor → Profile (gauge, low flag); change rows |
| 6 | Review queue + keys + undo | Moves → Website changes (j/k/c/r/u/e, Undo toast) |
| 7 | Schedules + run log | Competitors (schedule select), Competitor → Tracked pages, Settings → Schedules, Runs |
| 8 | Evidence viewer | "Evidence in page" / "Show in the page text": drawer with highlighted excerpt, URL and time, JSON export |
| 9 | Strategic moves | Command centre, Moves → Strategic moves (confirm/reject), Competitor → Moves & timeline |
| 10 | Positioning | Positioning: matrix (click ✓ for evidence), pricing ladder, gaps, only you, overlap |
| 11 | Battlecards | Battlecards: view, edit, rebuild, PDF |
| 12 | Visual change | History → Visual before/after slider + pixel diff; Competitor → Screenshots |
| 13 | Hiring signals | Competitor → Hiring (trend chart, departments, roles with evidence) |
| 14 | Weekly briefing | Briefings: archive, generate, MD/HTML/PDF; Command centre preview |
| 15 | Alerts | Alerts: inbox, rules CRUD, channels with setup hints and Send test; top-bar radar + badge; toasts |
| 16 | Ask RivalWatch | Ask: example prompts, cited answers, "no evidence" state, company scope |
| 17 | Competitor discovery | Discovery: find, approve/dismiss, then pick pages |
| 18 | External intelligence / Company 360 | Competitor → Company 360: coverage meter, facts, sentiment, tech, news, funding/leadership, possible-match confirm, refresh; Settings → connectors + grounding usage |
| — | Demo/Real switch | Top bar (all pages), Settings, Ctrl+K |
| — | CSV/JSON export | Settings → Export; evidence drawer → snapshot JSON |
| — | Model ids, retry/delay, thresholds | Settings → Models, Pipeline |
| — | Evaluation | Evaluation (blind set, mean (min–max), not-for-paper banner when applicable) |
| — | Methodology | Methodology (architecture, algorithm, change types, confidence, ethics, F1–F10, future work) |
| — | Command palette / shortcuts | Ctrl+K anywhere in the app; `?` help; g + letter |

**Signature details**: (1) the radar sweep in the top bar pings on alert arrival and carries a sliding unread badge; (2) evidence is shown as scissor-cut dossier clippings
with highlighter marks; (3) significance is shown as signal strength (a 4th bar lights while new); (4) the price-move ticker; (5) the Company 360 coverage meter; (6) the live algorithm lanes.

### Part C — Motion
- React Bits: DecryptedText (hero headline, ~1.2 s, once) and CountUp (headline stats). Nothing else.
- GSAP (`useGSAP`, scoped, `gsap.matchMedia` for reduced motion): hero intro ≤1.4 s; pinned what→why→do story with scrub + snap (desktop); packets along the architecture bus, with each layer lighting in turn (plays only on screen); live-run lanes rise and cells pulse on state change; timeline-scrub span on transforms; chart bar and area entrances; list and diff staggers (40 ms, max 6).
- transitions-dev (snippets verbatim in `app/transitions.css`): modal + palette (`.t-modal`), toast (`.t-toast`), diff expand (`.t-acc`), confirm/reject (`.t-success-check`), alert arrival (`.t-badge`). The drawer uses the panel clock and the tabs use the sliding pill.
- transitions-polish applied: about 20 ad-hoc durations and easings mapped to tokens by usage (hover → quick; state/toggle/arrive → fast; skeleton → linear; demo stagger 60 → 40 ms). The radar ping, ticker and breathe loops have no matching token usage and were left as is.
- Lenis runs on the landing page only (`app/(marketing)`), driven by the GSAP ticker. Everything stops under `prefers-reduced-motion`. Only transform and opacity animate.

**Fixes found while checking**: the shell needed a Suspense boundary for `usePathname` on dynamic routes; refs were written during render (moved to layout effects);
horizontal overflow at 360 px from unbroken mono tokens (fixed with `overflow-wrap`); the positioning baseline column was sorted last (integer-like object keys); the History default pair was identical snapshots (it now uses the last real change); the skip link was visible after navigation; GSAP "Invalid scope" warnings came from hooks running on unmounted lists.

**Skills invoked (Sprint 3)**: taste-skill (design-taste-frontend: palette and type dealt), designlang:extract (posthog.com, density only), dataviz (palette validator script),
gsap-react, gsap-scrolltrigger, gsap-timeline, gsap-performance, React Bits (shadcn registry: DecryptedText, CountUp), transitions-dev, transitions-polish, playwright-cli (all screenshots and interaction checks).
The impeccable design hook ran automatically on every edit. impeccable critique/audit/polish is planned for Sprint 4.

## Phase 3: production-ready, quality pass, evaluation (2026-12-11)
- **Kept lean (user decision):** no Docker, no Alembic, no e2e harness. The app runs locally via `start.cmd`.
- **Added:** scheduler jobs persist in the app DB (APScheduler SQLAlchemy job store), so restarts keep next-run times and pending retries, and missed runs fire once.
  Also: a per-IP write rate limit (`RATE_LIMIT_PER_MIN`), a DB check in `/health`, and GitHub Actions CI (pytest, ruff, tsc, eslint, next build).
- **Quality pass:** playwright-cli check of 15 routes, dark and light, at 1280 and 390 px, against the production build: 0 console errors.
  - Fixed: the Positioning price-ladder labels overflowed the page (edge labels are now anchored inside the track, and the ladder scrolls within its panel on narrow screens).
  - Keyboard: every control shows focus, and Ctrl+K navigates.
  - The custom-watch editor was checked end to end: add with Enter, saved to the API, removed.
- **Speed:** API reads take 3–40 ms. Pages take ~60 ms on the production build and ~200 ms on `next dev`.
- **Tests:** 183 backend tests pass and ruff is clean. tsc, eslint and the build are clean.
- **Evaluation:** waiting for the team to sign GROUND_TRUTH_REVIEW.md. After that: `python -m evaluation.evaluate` and `python -m evaluation.run_benchmark --provider gemini` from the repo root on p4/s3.
- **Limitations recorded** on the Methodology page (F11–F13).

## Transformation (branch feat/transformation, 2026-12-18)
- **Increments:** A security `8230972`, B ranked alerts `4f0875a`, C move briefs `400eb24`, D s4/p5 pricing `31f840b`.
  The full write-up is `docs/TRANSFORMATION_REPORT.md` (audit, research, strategy, unit economics, architecture,
  roadmap), with `docs/THREAT_MODEL.md` alongside.
- **README overclaims corrected:** `impact_severity` is a rule table, not calibrated; the schema is s3/s4, not s2;
  Postgres via `DATABASE_URL` is untested.
- **Methodology page:** F14–F17 added (untuned alert threshold and severity; regex brief gate and brief eval not
  run; s4/p5 runs pending, R6 limits, blind2 author coupling; moves-p2 vs. the published moves-p1 metrics and the
  demo replay shim).
- **Final verification:** 296 backend tests pass; ruff, tsc, eslint and build are clean. Manual SSRF (422) and CSRF
  (403) checks pass. playwright-cli on 7 routes × dark/light × 1280/390 px: 0 console errors. Fixed the pre-existing
  390 px overflow on `/history/[pageId]`.
- **Open (gated on the user's go-ahead):** the D Gemini sequence (tuning_s4 p5 → blind2 p4 → blind2 p5 → blind p5 →
  heldout p5, 3 draws each), the brief eval (39 calls), and re-recording the demo on moves-p2 (~43 calls).
