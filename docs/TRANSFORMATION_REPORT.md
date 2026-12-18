# RivalWatch transformation report

Branch `feat/transformation`, 2026-12-18. This report covers the Phase 0 audit, Phase 1 research, the Phase 2/3
strategy and architecture, and the four build increments that were committed:

| Increment | Commit | What |
|---|---|---|
| A Security | `8230972` | SSRF guard (`netguard.py`), proxy CSRF + `UI_PASSCODE` gate, untrusted-data rule in prompts, cleaner drops hidden text. Details: [THREAT_MODEL.md](THREAT_MODEL.md) |
| B Ranked alerts | `4f0875a` | Explainable relevance score (`ranking.py`), digest job, feedback, customer priorities |
| C Move briefs | `400eb24` | Decision-support briefs (`move_brief.py`) with a citation/intent gate and a rule fallback |
| D s4/p5 pricing | `31f840b` | Pricing terms schema s4, prompt p5, validator R6, detector `pricing_tiers.terms`, frozen blind2 set |

Evidence labels used throughout: **confirmed** (checked in our code, our data, or a page we opened),
**marketing claim** (a vendor saying it about itself or about a rival), **third-party estimate**, and
**unverified** (a search-result summary of a page we did not open, or a figure that sources disagree on).

---

## 1. Phase 0 audit

### 1.1 Baseline and final checks

| Check | Before work (2026-12-18) | After increments A–D (this report) |
|---|---|---|
| `pytest -q` (backend) | 216 passed | 296 passed |
| `ruff check .` | clean | clean (backend + evaluation) |
| `npx tsc --noEmit` | clean | clean |
| `npm run lint` | clean | clean |
| `npm run build` | clean | clean |

### 1.2 Implementation inventory (file:line evidence)

| Area | Status | Evidence |
|---|---|---|
| Multi-lane collection (web, feeds, ATS, manual snapshot) | implemented | `collector.py`, `ingest/connectors/{ats,feed}.py`, `api.py` manual snapshot route |
| SSRF protection | implemented in A (was missing) | `netguard.py`; before A only a scheme check (`api.py:76 _http_url`) |
| Structured extraction (Gemini + Pydantic, repair, retry) | implemented | `extractor.py`, `validator.py` R1–R6, `schema.py` s3/s4 |
| Hash skip of unchanged pages | implemented | `pipeline.py` + `cleaner.py`; blind run saved 10/30 model calls (`evaluation/RESULTS.md` §1) |
| Change detection, hybrid rules + embeddings | implemented, evaluated | `change_detector.py`; blind hybrid F1 0.973 on GT profiles, 0.750 end to end |
| `impact_severity` | **implemented, NOT calibrated** | `change_detector.py:95` is a fixed rule table; the module docstring (`:27`) says "NOT yet calibrated". The README said "calibrated" (corrected) |
| Confidence score | heuristic, partly calibrated | weights tuned on the tuning split (`tuned_params.json`); blind ECE 0.114 |
| Evidence gate / citations | implemented | `evidence.py`, R4 verbatim evidence, move gate in `moves.py` |
| Ask (grounded Q&A) | implemented, **won't scale** | `ask.py:185-189` loads every chunk and computes cosine in Python per question: O(chunks) per query |
| Alerts | was fixed rules, ranked in B | `alerts.py`; `ranking.py` (B) adds score, digest and feedback |
| Move "so what" | was one line, briefs in C | `moves.py:34 MoveOut`; `move_brief.py` (C) |
| Pricing terms (min seats, discounts, promos, overage) | missing before D, now s4 | `schema.py` s4 types, detector field `pricing_tiers.terms` |
| Postgres | **advertised, not tested** | `store.py:395-396` rewrites the URL to psycopg2, `requirements.txt:10`; no test or CI job runs on Postgres |
| Write rate limit | implemented, **single process only** | `api.py:708 RateLimiter` is in memory |
| Scheduler | implemented, **single process only** | `scheduler.py:48 BackgroundScheduler`; two API processes would double-fire jobs |
| SQLite concurrency | adequate for one team | `store.py:398 check_same_thread=False`; writes serialise |
| Demo replay | implemented, carries a shim | `demo/replay.py PRE_RULE_VERSIONS` maps moves-p2 → p1 recordings |
| Positioning | implemented | `positioning.py:38` runs one LLM call at a time (`ThreadPoolExecutor(max_workers=1)`) |

### 1.3 Architecture audit and technical debt

1. **One process by design.** Rate limiter, scheduler and LLM call budget (`MAX_RPM`) all assume one API process.
   This is fine for the target deployment (one team, one machine) and is the main thing to change before any
   hosted multi-team offer (§4.3).
2. **Retrieval is a full scan** (`ask.py:185`). It is fine at thousands of chunks and becomes slow and memory-bound at
   ~10^5. Migration trigger and path: §4.3.
3. **Severity is a rule table** presented as calibrated. Fix the wording now (done in README). Calibrate it only on
   labelled tuning data, never on blind sets.
4. **Cleaner hash sensitivity** (Methodology F10): in-paragraph re-wraps change the hash and cost a model call. Left
   unfixed on purpose to keep the blind numbers valid.
5. **Version shims.** Demo replay maps moves-p2 to p1 recordings. Re-recording costs ~43 Gemini calls and removes the shim.
6. **Prompt versions vs. published metrics.** The moves prompt is now `moves-p2` (untrusted-data rule from A). The
   tier-2 LLM move metrics in `RESULTS.md` were measured on `moves-p1`.

### 1.4 Security report

The full STRIDE analysis is in [THREAT_MODEL.md](THREAT_MODEL.md). Findings that drove increment A, all confirmed in code
before A:

- **SSRF:** any http(s) URL was fetched, including loopback, private, link-local and metadata IPs. Fixed by
  `netguard.py` (resolves, blocks non-global IPs, checks every redirect hop and, in Playwright, every subresource; `ALLOW_PRIVATE_HOSTS` for local testing). Residual risk: DNS rebinding between check and connect.
- **Proxy auth/CSRF:** `frontend/proxy.ts` attached `API_TOKEN` to every request and stripped `Origin`. Fixed with an
  Origin check and an optional `UI_PASSCODE` gate (`lib/gate.ts`, `/login`).
- **Prompt injection:** page text was not marked untrusted, and the cleaner kept `hidden` / `display:none` text. Fixed
  with `UNTRUSTED_DATA_RULE` in every LLM prompt (`extractor`, `moves`, `move_brief`, `battlecards`, `briefing`, `ask`, `competitor_discovery`) and hidden-text removal in `cleaner.py`. Residual risk: the rule is a
  prompt-level defence (see Hines et al. and Yi et al. in §2.3). It is not a guarantee.
- **XSS:** no finding (`render.py` escapes, React escapes; the only `dangerouslySetInnerHTML` is the theme script).

### 1.5 README claims checked against code

| README claim | Verdict | Action |
|---|---|---|
| "calibrated `impact_severity`" | **overclaim**: rule table, not calibrated (`change_detector.py:27,95`) | reworded |
| `schema.py` "(s2)" | **stale**: s3 is the default, s4 adds pricing terms | corrected |
| "Set `DATABASE_URL` for Postgres" | works in code, **untested** | "untested" added |
| "runs 100% offline with zero LLM API calls" (sandbox) | confirmed (replay of recordings) | none |
| "3-run blind held-out benchmark" | confirmed (p4/s3, 3 draws, `RESULTS.md` §1) | none |
| "Every Move… must cite verified Change IDs" | confirmed for moves (gate) and briefs (C) | none |

### 1.6 Known limitations (carried into the Methodology page)

- `ALERT_IMMEDIATE_MIN=0.6` is an **untuned prior**. On the demo data it cuts pushes 39 (old) → 31 (dedupe) → 27 (ranked).
  Tune only on a labelled tuning split.
- The brief **intent gate is a regex** (INTENT unless HEDGE in the same line). It misses intent phrased without the
  listed verbs and can over-block hedged lines. The brief Gemini eval has **not been run**:
  `python -m evaluation.eval_briefs --count` = 13 blind moves → 39 calls for 3 draws (up to ~78 with retries).
- **R6 checks that numbers are present, not what they mean.** "30" in "until 30 November" grounds `trial_days=30`.
- **blind2 is author-coupled:** its README, the s4 attribute definitions and the p5 rules come from the same plan
  spec and the same author. It is blind to tuning, not independent of the authors. A p5 line about tables/add-ons
  was removed because it had been shaped by seeing blind2, so p5 stays blind-agnostic.
- `tuning_s4` is a new split (`fixtures/tuning_s4`). The existing tuning split is unchanged.
- **D Gemini runs partly done (2026-12-18, gemini-3.5-flash-lite, 3 draws, temperature 0, seed 42).** Valid:
  tuning_s4 p5 (`results.tuning_s4.p5.json`; s4 terms micro F1 0.946 (0.946–0.946), hallucinated-term rate 0,
  extraction micro F1 0.955, e2e change F1 0.933; p5 was not changed after it). Invalid, kept untracked as
  `results.<split>.<ver>.incomplete.json`: blind2 p4 (3 calls failed), blind2 p5 (5), blind p5 (6). Gemini returned
  sustained 503 "high demand" and those calls gave up after 6 attempts, and the harness scored them as extraction
  failures, so their numbers describe the outage rather than the model (blind2 p5 change F1 0.24 is one such
  artefact). `evaluate.py` now flags this (`api_failures`, `.incomplete.json`, RESULTS.md not rewritten). Pending:
  re-run blind2 p4, blind2 p5, blind p5 when Gemini is stable (finished calls are cached per draw, so only the
  failed calls and what depends on them are re-sent), then heldout p5 (not attempted: Gemini still overloaded).
  The brief eval stopped on its circuit breaker (4 attempts per call, the run stops at the first give-up) after
  6 API calls in draw 0; nothing was written. The invalid blind numbers were seen but led to no prompt, model or
  threshold change (only the harness guard above). `EXTRACTION_VERSION` stays `p4` until results justify p5.
- Regenerating `RESULTS.md` now would change only the sign-off status line (pre-existing per-row sign-off rule).
- The Priorities editor lives in Alerts → Rules (plus an onboarding step), not Settings: a deviation from the plan.

---

## 2. Phase 1 research

**Method and limits.** Searches were run 2026-12-18 (web search, "standard"). Competitor facts come from
search-result summaries of vendor and review pages. Those pages were **not opened** one by one, so every competitor
price is labelled unverified, marketing claim or third-party estimate. Papers were opened on their arXiv abstract or
publisher landing page (not full text). Three planned sources could not be opened (Kohlschütter et al. WSDM 2010:
404; Chawathe et al. 1996: TLS failure; Joachims KDD 2002: PDF not parsed), so **they are not cited**. As a result,
DOM-diffing / boilerplate-removal literature is a gap in this report.

### 2.1 Competitor landscape

| Product | Category | Public price | Pricing basis | AI summary of changes | Noise controls | Label |
|---|---|---|---|---|---|---|
| Crayon | Enterprise CI | not published; ~$25–40K/yr typical | competitors tracked + packaging | not publicly documented here | curation by analysts | third-party estimate (Vendr via ZoomInfo; Prospeo) |
| Klue | Enterprise CI | not published; ~$16–46K/yr range | per user, tiered | not publicly documented here | curation | third-party estimate (Prospeo); G2 4.7/5, 443 reviews |
| Kompyte (Semrush) | CI + battlecards | not published | competitors + users | not publicly documented here | not publicly documented | unverified (G2 "no pricing", Fitgap) |
| Contify | Market intelligence | not published; ~$25–60K/yr | quote | not publicly documented here | not publicly documented | third-party estimate (Prospeo) |
| AlphaSense | Market research | seat-based; $129/user/mo for one edition | per seat | not publicly documented here | not publicly documented | unverified (TrustRadius) |
| Similarweb | Traffic/digital CI | $125/mo yearly, $149 monthly entry; $333 next tier | per user | not publicly documented here | n/a | marketing claim (vendor pricing page, via search) |
| Visualping | Page change monitor | Free 5 pages/150 checks; $10/mo 10 pages; Business from $100/mo (200 pages, 20K checks) | pages + checks | not publicly documented here | visual-area triggers | unverified (sources disagree; older reviews differ) |
| Distill.io | Page change monitor | Free; $15 / $35 / $80 per mo; extra 4,000 checks per $1 | monitors + checks | not publicly documented here | selectors | unverified (third-party listings, Sep–Nov 2026) |
| Changeflow | AI change monitor | from $99/mo annual | flat, "not per check" | "explains what changed and why it matters" | AI filtering | marketing claim (vendor llms.txt and pages) |
| Competiflow | Indie competitor monitor | freemium, from $19 | checks/pages | not publicly documented here | not publicly documented | unverified (PeerPush, toolradar) |
| Panoramata | Marketing-asset tracking (emails, ads) | €99 / €149 / €379 per mo | plan | not publicly documented here | n/a | unverified (aggregators disagree on currency and price) |
| Owler | Company news | free (5 companies); paid tiers disputed ($39/mo vs $350/mo) | plan | n/a | n/a | unverified (sources conflict) |
| WatchMyCompetitor | Analyst-curated CI | not published | quote | analyst curated | one reviewer: "some information not always relevant" | Gartner Peer Insights review (observed, n=1) |
| "Rival Signals", "Competitor Watch" | not found | | | | | no public source found |

**Naming risk (observed):** a different product called **"RivalWatch"** ("track your competitors", weekly AI report,
Growth+ instant alerts) is listed on Product Hunt and G2. This is a naming conflict to resolve before any launch.

The plan's 20 comparison dimensions were reduced to the six above, because only these had public evidence. Integration
depth, SSO, data retention, API access, accuracy claims and the rest would be guesses, so they are left out.

### 2.2 Customer pain (observed vs. hypothesis)

| Pain | Evidence | Status |
|---|---|---|
| Enterprise CI is expensive ($25K+/yr) for small teams | third-party estimates above; G2 cons "Expensive" (45 reviews) and "High Costs" (39) for Klue | observed (review aggregates) |
| Alert noise / fatigue | Klue page quoting a customer on Crayon's "noise" (marketing claim); Cotera blog: 40–60 alerts/day, 2–3/week actionable (vendor blog, anecdote); Gartner reviews of Crayon ("sifting through noise") and WatchMyCompetitor | observed, but mostly from vendors with an interest |
| Tools underused after purchase | Cotera: "more than half" say their CI tool is underused | marketing claim (unsourced survey) |
| Getting to the answer takes too long; want it in Slack | Gartner review of Crayon (3.0, June 2026) | observed (n=1) |
| Teams want "why it matters", not "what changed" | Changeflow and Klue both sell this | hypothesis (needs interviews) |
| Buyers need to trust that a price change is real before acting | our own design premise | hypothesis (needs interviews) |

No Reddit threads came up in the searches; Reddit is not represented. All of these need 5–10 customer interviews
before they drive pricing.

### 2.3 Academic foundations (16 papers, abstract/landing page read)

| # | Paper | Venue | Method → finding | Limit | RivalWatch change |
|---|---|---|---|---|---|
| 1 | Greshake et al., *Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection* | arXiv 2023 | Taxonomy + demonstrated attacks via retrieved data (Bing GPT-4 chat, code completion) | "effective mitigations are currently lacking" | A: page text treated as untrusted data; hidden-text removal |
| 2 | Hines et al., *Defending Against Indirect Prompt Injection Attacks With Spotlighting* | arXiv 2024 | Provenance-marking transformations; attack success >50% → <2% on GPT models | GPT-family only | A: `UNTRUSTED_DATA_RULE` + delimiters. Roadmap: datamarking (§3.4 card H) |
| 3 | Liu et al., *Prompt Injection attack against LLM-integrated Applications* (HouYi) | arXiv 2023 | Black-box injection; 31 of 36 real apps vulnerable | | A: threat model; schema-constrained outputs, no tools |
| 4 | Yi et al., *Benchmarking and Defending Against Indirect Prompt Injection Attacks on LLMs* (BIPIA) | KDD 2025 | LLMs "universally vulnerable"; explicit-reminder (black-box) defence gives substantial mitigation | black-box defence weaker than white-box | A: explicit reminder in every prompt; residual risk stated |
| 5 | Manakul et al., *SelfCheckGPT* | EMNLP 2023 | Sampling-consistency hallucination detection beats grey-box baselines | tested on WikiBio | Roadmap: cross-draw agreement as a confidence signal (draws already run) |
| 6 | Es et al., *Ragas: Automated Evaluation of RAG* | arXiv 2023 | Reference-free faithfulness / relevance metrics | no numbers in abstract | Ask: faithfulness check of answers vs. retrieved chunks (roadmap) |
| 7 | Gao et al., *Enabling LLMs to Generate Text with Citations* (ALCE) | EMNLP 2023 | Citation-quality metrics; best models lack full citation support 50% of the time on ELI5 | | C: briefs must cite change IDs; uncited lines dropped by the gate |
| 8 | Min et al., *FActScore* | EMNLP 2023 | Atomic-fact support; ChatGPT 58% on biographies; estimator <2% error | | C/D: line-level (atomic) gating of brief claims; R4/R6 per-field evidence |
| 9 | Tam et al., *Let Me Speak Freely?* | arXiv 2024 | Format restrictions degrade reasoning; stricter = worse | | D: keep schema for extraction (not reasoning); briefs reason in text, then are gated |
| 10 | Guo et al., *On Calibration of Modern Neural Networks* | ICML 2017 | Modern nets poorly calibrated; temperature scaling works | | ECE/Brier reported; severity/confidence calibration on tuning split only |
| 11 | Geifman & El-Yaniv, *Selective Classification for Deep Neural Networks* | arXiv 2017 | Reject to meet a risk target (2% top-5 error at ~60% coverage) | | B: immediate vs. digest is selective delivery; threshold to be set for a target precision |
| 12 | Kadavath et al., *Language Models (Mostly) Know What They Know* | arXiv 2022 | P(True) self-evaluation is informative and scales | P(IK) calibration poor on new tasks | Self-confidence weight kept at 0.5 but never used alone (F9) |
| 13 | Kuhn et al., *Semantic Uncertainty* | ICLR 2023 | Meaning-clustered entropy predicts QA accuracy | | Roadmap: agreement across draws on extracted values as uncertainty |
| 14 | Li et al., *Deep Entity Matching with Pre-Trained Language Models* (Ditto) | VLDB 2021 | Fine-tuned LMs, up to +29% F1; 96.5% F1 on company datasets | needs labelled pairs | External-news entity resolution: rules now; Ditto-style matcher only if labelled pairs grow |
| 15 | Alahmadi et al., *99% False Positives* (SOC analysts) | USENIX Security 2022 | Most false positives are benign triggers; alarms should be Reliable, Explainable, Analytical, Contextual, Transferable | qualitative, 20+21 practitioners | B: every ranked alert shows why it scored (competitor weight, keyword hits, severity) |
| 16 | Fetterly et al., *A Large-Scale Study of the Evolution of Web Pages* | Softw. Pract. Exper. 2004 | 150M pages weekly × 11 weeks; larger pages change more often and more | | Hash skip + cadence: cost model assumes most checks find no change; measure per page |

### 2.4 Pricing-page scenario catalogue (for blind2, described not copied)

Patterns seen in public pricing pages, used to define s4 attributes (D): per-seat with minimum seats; "from $X"
qualifiers; annual vs. monthly list price with an "X months free" discount; time-limited promotional prices;
usage overage beyond an included quota; regional / currency-specific prices; per-tier trial lengths; features moving
between tiers. blind2 (fernloop, quaymint) was authored from this catalogue and frozen before any p5 iteration.

---

## 3. Strategy

### 3.1 ICP, personas, JTBD

- **ICP (recommendation, hypothesis):** a product marketer or founder at a 20–200-person B2B SaaS company, with 3–15
  named competitors and no CI budget of $25K+/yr. Evidence: the enterprise price band (§2.1) prices this segment out,
  and cheap page monitors don't explain changes.
- **Personas:** (1) PMM who owns battlecards; (2) founder/CEO who wants a weekly "what moved"; (3) AE who needs a
  trustworthy answer before a call.
- **JTBD:** "When a competitor changes price or packaging, tell me with proof, tell me what it might mean, and don't
  bother me with the rest."
- **Positioning:** evidence-gated CI. Every claim links to a verbatim snapshot excerpt. Fewer, ranked alerts. Priced
  per monitored page, not per seat.

### 3.2 Feature priorities

- **P0 (built):** SSRF/CSRF/injection hardening (A), ranked alerts + digest + feedback (B), move briefs with gates (C),
  pricing terms (D).
- **P1:** Slack delivery of digests (Gartner review asks for it); calibrate severity and `ALERT_IMMEDIATE_MIN` on a
  labelled tuning split; run the gated Gemini evals (D, briefs); re-record demo on moves-p2; rename (naming conflict).
- **P2:** ANN retrieval for Ask; spotlighting/datamarking; cross-draw agreement as confidence; Postgres CI job.
- **Rejected for now:** accounts/multi-tenancy, queues, Docker, social/LinkedIn/G2 scraping (ToS), win/loss call
  analysis, unlimited monitoring.

### 3.3 Success metrics

Alert precision (share of immediate alerts marked useful via feedback) ≥ 0.6; ≤ 5 immediate alerts per user-week;
extraction F1 on blind sets reported as mean (min–max) over 3 draws; zero uncited claims shown; time from change to
alert < 24 h at daily cadence.

### 3.4 Unit economics

**Inputs (measured):**
- Tokens per extraction on real pages (`data/rivalwatch.db`, 59 live extractions from `snapshots.extraction_meta`):
  input mean 3,930 / median 2,854; output mean 1,752 / median 1,172. Fixture pages are smaller
  (mean ~1,100 in / ~780 out).
- Attempts per needed extraction: 29.7 attempts for 20 needed calls in the blind run → **1.48×** (validator retries).
- Hash skip: 10/30 calls saved on blind fixtures (**33%**). The fixtures change on purpose, so this is a floor. The
  real-page skip rate is **not measured** yet.

**Prices (Gemini 3.5 Flash-Lite, page fetched 2026-12-18, unverified):** ai.google.dev/gemini-api/docs/pricing now
redirects to aistudio.google.com/docs/pricing. The fetch summary gives Standard paid **$0.30 / 1M input, $2.50 / 1M
output**, Batch input $0.15, and a free tier. A search snippet of the same page gave $0.15 / $1.25. The model below
uses the higher figure. Re-check on the page before quoting.

**Cost per extraction** (mean tokens, higher price): 3,930 × $0.30/1M + 1,752 × $2.50/1M ≈ **$0.0056**.

**Cost per monitored page per month** = checks × (1 − skip) × 1.48 × $0.0056:

| Cadence | Checks/mo | Cost/page/mo (33% skip) |
|---|---|---|
| Daily | 30 | ≈ $0.165 |
| Weekly | 4.33 | ≈ $0.024 |

Downstream calls (moves, briefs, battlecards, embeddings) run per *change*, not per check. Their tokens are not yet
measured. A 1.5× buffer covers them until they are.

**Pricing model (hypothesis):** tiers by monitored pages and cadence, with hard caps and paid overage. Never
"unlimited". For example: Starter 50 pages weekly; Team 200 pages daily. Worst-case Team LLM cost is
200 × $0.165 × 1.5 ≈ $50/mo, so a price near $199/mo keeps ≥ 75% gross margin on LLM cost before hosting. Set prices
only after interviews (§2.2) and a measured real-page skip rate.

### 3.5 Improvement cards

Each card has 12 fields: problem · competitor solution · verified limitation · foundation · solution · code changes ·
complexity · infrastructure · API cost · success criteria · priority · status.

**A. Security hardening.** Problem: SSRF, proxy CSRF, indirect injection (§1.4). Competitor solution: not publicly
documented. Verified limitation: confirmed in our code before A. Foundation: papers 1–4. Solution: netguard, Origin
check + passcode, untrusted-data rule, hidden-text removal. Code: `netguard.py`, `proxy.ts`, `lib/gate.ts`,
`cleaner.py`, every LLM prompt. Complexity: M. Infra: none. API cost: none. Success: 422 on private URLs, 403 on cross-origin
POST, tests green. Priority: P0. Status: committed `8230972`.

**B. Ranked alerts, digest, feedback.** Problem: every matching change pushed at once (`alerts.py`). Competitor
solution: analyst curation (Crayon/Klue), AI filtering (Changeflow, marketing claim). Verified limitation: noise
complaints (§2.2), mostly vendor-sourced. Foundation: papers 11, 15. Solution: explainable score, immediate vs.
digest, feedback, priorities. Code: `ranking.py`, `alerts.py`, `scheduler.py`, alerts UI. Complexity: M. Infra: none.
API cost: none. Success: alert precision ≥ 0.6 from feedback. Priority: P0. Status: committed `4f0875a`; threshold
untuned.

**C. Decision-support move briefs.** Problem: a one-line `so_what` (`moves.py:34`). Competitor solution: "why it
matters" summaries (Changeflow, marketing claim). Verified limitation: not testable from outside. Foundation:
papers 7, 8. Solution: alternative explanations, unknowns and actions, each citing change IDs, with an intent gate and
a rule fallback. Code: `move_brief.py`, `/moves/{id}/brief`, `move-brief.tsx`. Complexity: M. Infra: none. API cost: 1
call per move on demand, cached. Success: 0 uncited lines; Gemini eval on 13 blind moves × 3 draws. Priority: P0.
Status: committed `400eb24`; eval not run.

**D. s4/p5 pricing terms.** Problem: s3 misses minimum seats, discounts, promos, overage, regional prices and tier
moves. Competitor solution: not publicly documented. Verified limitation: confirmed in `schema.py` s3. Foundation:
papers 8, 9. Solution: s4 schema, p5 prompt, R6, `terms` diffs, "moved A → B". Code: `schema.py`, `extractor.py`,
`validator.py`, `change_detector.py`, evaluation. Complexity: L. Infra: none. API cost: same calls, slightly longer
output. Success: blind2 p5 ≥ p4 on terms F1 over 3 draws with no regression on blind. Priority: P0. Status: committed
`31f840b`; Gemini runs gated.

**E. Calibrate severity and the alert threshold.** Problem: rule table, untuned 0.6. Foundation: papers 10, 11.
Solution: label tuning-split alerts and fit. Code: `eval_alerts.py`, `tuned_params.json`. Complexity: S. Infra: none.
API cost: none. Success: reported ECE; target precision met. Priority: P1. Status: not started.

**F. Scalable retrieval for Ask.** Problem: full scan (`ask.py:185`). Solution: ANN index (sqlite-vec or pgvector at
migration). Trigger: >50K chunks or p95 Ask latency > 2 s. Complexity: M. Infra: extension. API cost: none.
Priority: P2. Status: not started.

**G. Slack digest delivery.** Problem: users want CI where they work (Gartner review). Solution: Slack webhook channel
beside Telegram/SMTP. Complexity: S. Infra: none. API cost: none. Priority: P1. Status: not started.

**H. Spotlighting/datamarking.** Problem: the explicit reminder alone is a partial defence (paper 4). Solution:
datamark page text (paper 2) and measure on an injection fixture set. Complexity: S. Infra: none. API cost: small
token increase. Success: attack success rate on fixtures reported. Priority: P2. Status: not started.

---

## 4. Architecture

### 4.1 Current

```text
Browser ─► Next.js (proxy.ts: Origin check, passcode gate, adds API_TOKEN) ─► FastAPI (127.0.0.1:8000)
                                                                               │
  Scheduler (APScheduler, jobs in DB) ─► Pipeline: collect (netguard) ─► clean (hidden text dropped) ─► hash
     ─► skip if unchanged ─► Gemini extract (p4/p5, untrusted-data rule) ─► validator R1–R6 ─► detector
     ─► moves (gate) ─► briefs (gate) ─► ranking ─► immediate alert | digest ─► Telegram / SMTP
  SQLite (data/rivalwatch.db) · LLM content-hash cache · Ask: keyword/embedding retrieval over evidence chunks
```

Security boundaries are listed in THREAT_MODEL.md (browser→proxy, proxy→API, extension→capture route,
collector→internet, page text→LLM, outbound channels).

### 4.2 AI pipeline and evaluation architecture

Versioned prompts (`EXTRACTION_VERSION`, `moves-p2`, `brief-p1`) are recorded with every result. The splits are
tuning, tuning_s4, development (not blind), blind (p4/s3 paper numbers) and blind2 (frozen by SHA-256 manifest before
p5 iteration). Every LLM metric is reported as mean (min–max) over ≥ 3 draws with temperature 0 and a fixed seed.
FakeLLM runs are marked `not_for_paper`.

### 4.3 Migration paths (documented, not built)

| Change | Trigger | Path |
|---|---|---|
| Postgres | > 1 concurrent writer process, or measured SQLite lock waits | `DATABASE_URL` already supported. Add a CI job on Postgres first, then Alembic |
| Queue + workers | > 1 API process, or runs blocking the API | move `pipeline.run` behind RQ/Celery; scheduler enqueues only |
| Shared rate limit / scheduler lock | > 1 API process | Redis-backed limiter; one scheduler leader |
| Object storage | screenshots > a few GB | S3-compatible store for `data/screenshots` |
| Multi-tenancy | > 1 paying team on one deployment | `workspace_id` on every table + auth; until then one deployment per team |
| ANN retrieval | §3.5 F | sqlite-vec / pgvector |

---

## 5. Roadmap (ordered)

1. Get the user's go-ahead and a teammate's yes on the blind2 judgement calls, then run the D Gemini sequence (§1.6),
   reported as mean (min–max).
2. Run the brief eval (39 calls) and record it in `results.briefs.json`.
3. Resolve the naming conflict.
4. Customer interviews (5–10) to test the §2.2 hypotheses and the pricing model.
5. Card E (calibration), card G (Slack).
6. Re-record the demo on moves-p2; re-run tier-2 moves on moves-p2.
7. Cards F and H; migration paths only when their triggers fire.

---

## 6. Final verification (2026-12-18)

- **Backend:** `pytest -q` 296 passed (6 min 43 s); `ruff check . ../evaluation` clean. The working tree included
  the user's own uncommitted 429 fix and `test_llm_rate_limit.py`.
- **Frontend:** `tsc --noEmit`, `npm run lint` and `npm run build` clean, both before and after the last UI edits.
- **Manual security checks** (production build + API): a cross-origin `POST /rw-api/runs` returned **403**. A company
  with `http://127.0.0.1:8000/health` returned **422** ("non-standard port 8000"), and one with
  `http://169.254.169.254/` returned **422** ("resolves to a non-public address").
- **Browser (playwright-cli, `next start`):** run on an offline scratch copy of the Sandbox database with no Gemini
  key, so no real data and no API calls were involved. Routes `/alerts`, `/settings`, `/moves`, `/history`,
  `/history/7`, `/positioning` and `/methodology` were checked in dark and light at 1280 and 390 px: **0 console
  errors**. Feature checks:
  - Alerts show the explainable score and "pushed now" vs. digest.
  - The move "Decision brief" panel renders the rule template with cited change IDs.
  - The Positioning table view has the Terms column.
  - The History diff shows "Modified · Pricing terms · Pro · High impact" with before/after excerpts. The Sandbox
    data has no s4 profiles, so this was checked by adding `min_seats` + `terms_evidence` to two snapshots in the
    scratch copy only.
- **Found and fixed:** `/history/[pageId]` overflowed horizontally at 390 px. The snapshot cards (grid items with
  truncated text) lacked `min-w-0`. This bug predates the branch (b0eb49d) and is fixed with one class.
- **Not run (gated, see §1.6):** the D Gemini sequence and the brief eval.
