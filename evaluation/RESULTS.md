# RivalWatch — Evaluation results

> Ground truth must be signed off in `GROUND_TRUTH_REVIEW.md` before any number is quoted. Matching rules: M1–M6 (`gt.py`), ER1/DD1 (connector GT files), MV1 (moves GT files).

> **STATUS — NOT YET QUOTABLE IN THE PAPER.** Ground-truth sign-off: **0 of 3 reviewers** have signed and **0 of 35 per-page rows** are reviewed (`GROUND_TRUTH_REVIEW.md` is the source of truth). Every number below is measured against ground truth that has not been signed off.
>
> **STALE — 1. Blind held-out set — numbers for the paper:** generated on prompt/schema `p2/s1`, but the code is now `p3/s2`. These numbers do not describe the shipped code. Re-run `backend/.venv/Scripts/python -m evaluation.evaluate` (needs `GEMINI_API_KEY`) before quoting them.
>
> **STALE — 2. Development set (not blind) — for reference only:** generated on prompt/schema `p2/s1`, but the code is now `p3/s2`. These numbers do not describe the shipped code. Re-run `backend/.venv/Scripts/python -m evaluation.evaluate` (needs `GEMINI_API_KEY`) before quoting them.
>
> `BENCHMARK.md` (generated 2026-12-02T14:21:36+00:00) was run later on the current `p3/s2` and covers extraction, diff classification, Evidence Gate and lane coverage. Its extraction figures differ from the tables below because the two runs used different prompt versions; for those metrics use BENCHMARK.md, subject to the same sign-off.
>
> `—` means the value is absent from the results file (not measured or not applicable); it is never a zero.

## 1. Blind held-out set — numbers for the paper

Generated **2026-12-01T15:16:54+00:00** · provider **gemini** · model `gemini-3.5-flash-lite` · embeddings `gemini-embedding-2` · prompt/schema `p2/s1` · **3 independent draws** · sampling {'temperature': 0.0, 'seed': 42, 'seed_supported': True, 'draw': [0, 1, 2]}
Split: **blind held-out set** (13 tracked fixture pages × before/after). Params: tuned_params.json. Reworded threshold 0.84, pair threshold 0.7, confidence weights {'evidence': 0.1, 'match': 0.1, 'retry': 0.3, 'self': 0.5}.
> Authored and frozen (fixtures/blind/MANIFEST.sha256, verified before this run) on 2026-12-01 before any Sprint 2 tuning; never used for tuning or design decisions. Caveat: written by the same team/agent that built the system, so it is blind to tuning, not independent of the authors.

LLM-dependent values: **mean (min–max) over draws**. A single number means every draw gave the same value.

### Module level

| Metric | Value |
|---|---|
| Validator: malformed outputs rejected | 13/13 |
| Validator: valid outputs falsely rejected | 0/3 |
| Cleaner hash stability | 8/9 |
| Page discovery P / R / F1 | 1.000 / 1.000 / 1.000 |

Change detection on ground-truth profiles (detector alone):

| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| rule | 19 | 0 | 3 | 0.864 | 1 | 0.927 |
| hybrid | 18 | 1 | 0 | 1 | 0.947 | 0.973 |

External intelligence on recorded connector responses (deterministic, rules ER-a..f / DD-1..3):

| Metric | Value |
|---|---|
| Entity resolution accuracy | 1.000 (17 items; TP 11, FP 0, FN 0, TN 6) |
| Entity resolution P / R / F1 | 1.000 / 1.000 / 1.000 |
| 'Possible match - confirm?' abstentions | 0 on true matches, 3 on non-matches |
| Duplicate-story removal (pairwise) P / R / F1 | 1.000 / 1.000 / 1.000 |
| Event-type accuracy (matched items) | 1.000 (9/9) |

Strategic-move classification (GT profiles → detector → moves; MV1 = same type + shared evidence):

| Mode | TP | FP | FN | Precision | Recall | F1 | Significance in accepted set | Exact | Trap violations |
|---|---|---|---|---|---|---|---|---|---|
| rules only | 10 | 0 | 0 | 1.000 | 1.000 | 1.000 | 0.900 | 0.900 | 0 |
| LLM + gate | 8 | 0 | 2 | 1 | 0.800 | 0.889 | 1 | 0.500 | 0 |

LLM + gate: proposals hidden by the gate 1; move-confidence calibration ECE 0.182, Brier 0.117 over 9 shown moves. (Rules-only ECE 0.236.)

### End to end (fixture server → collector → cleaner → hash → Gemini → validator → detector)

| Metric | Value |
|---|---|
| Pages rendered / attempted | 20/26 |
| Page status correct | 25/26 |
| JS-rendered pages with content | 2/2 |
| Validator rejections of real model outputs | 1 (of 20 attempts) |
| Extraction micro P / R / F1 | 0.877 / 0.991 / 0.930 |
| Price / period / currency accuracy | 1 / 0.923 / 1 |
| Model calls saved by hashing | 11/30 |
| Confidence calibration ECE / Brier | 0.142 / 0.144 (80 items, 12 wrong) |
| Hiring: open-role totals correct | 4/4; department counts exact 4; trend label 2/2 |
| Visual change (per page) P / R / F1 | 1 / 1 / 1 (threshold 0.5% of page area) |

Change detection end to end (same extractions):

| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| rule | 18 | 1 | 8 | 0.692 | 0.947 | 0.800 |
| hybrid | 18 | 1 | 4 | 0.818 | 0.947 | 0.878 |

“Rendered” means the fetch did not end in `collection_failure` or `robots_blocked`. The fixtures include pages that are blocked or failing on purpose, so rendered < attempted is expected; “status correct” is the pass/fail measure.

Mean time per page with a model call: 7454 ms (per-draw means 7240–7622; n = 19/19/19 pages per draw). Local fixture server, full pipeline, including any LLM-cache hits (526 in this run), so this is pipeline time and not pure API latency. LLM usage: {'api_calls': 112, 'cache_hits': 526, 'retries_429_503': 1}. Wall time 681.1 s.

> **Model choice.** Extraction used gemini-3.5-flash-lite and embeddings gemini-embedding-2: gemini-2.5-flash is retired for new keys (404), and every full flash model (3.5-3.8) returned 503 'high demand' on 2026-11-30; gemini-3.8-flash was probed again on 2026-12-01 and still returned 503. Re-run on another model with: backend/.venv/Scripts/python -m evaluation.evaluate --model <id> --embed-model <id>

## 2. Development set (not blind) — for reference only

Generated **2026-12-01T14:49:15+00:00** · provider **gemini** · model `gemini-3.5-flash-lite` · embeddings `gemini-embedding-2` · prompt/schema `p2/s1` · **3 independent draws** · sampling {'temperature': 0.0, 'seed': 42, 'seed_supported': True, 'draw': [0, 1, 2]}
Split: **development set (not blind)** (13 tracked fixture pages × before/after). Params: tuned_params.json. Reworded threshold 0.84, pair threshold 0.7, confidence weights {'evidence': 0.1, 'match': 0.1, 'retry': 0.3, 'self': 0.5}.
> Detector design decisions (roles never paired; strategic fields never auto-hidden; tuned params loaded at startup) were made on 2026-11-30 AFTER inspecting results on this set, so it is no longer blind. Paper numbers come only from the blind held-out set.

LLM-dependent values: **mean (min–max) over draws**. A single number means every draw gave the same value.

### Module level

| Metric | Value |
|---|---|
| Validator: malformed outputs rejected | 13/13 |
| Validator: valid outputs falsely rejected | 0/3 |
| Cleaner hash stability | 8/8 |
| Page discovery P / R / F1 | 1.000 / 1.000 / 1.000 |

Change detection on ground-truth profiles (detector alone):

| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| rule | 12 | 0 | 4 | 0.750 | 1 | 0.857 |
| hybrid | 11 | 1 | 0 | 1 | 0.917 | 0.957 |

External intelligence on recorded connector responses (deterministic, rules ER-a..f / DD-1..3):

| Metric | Value |
|---|---|
| Entity resolution accuracy | 1.000 (5 items; TP 4, FP 0, FN 0, TN 1) |
| Entity resolution P / R / F1 | 1.000 / 1.000 / 1.000 |
| 'Possible match - confirm?' abstentions | 0 on true matches, 0 on non-matches |
| Duplicate-story removal (pairwise) P / R / F1 | 1.000 / 1.000 / 1.000 |
| Event-type accuracy (matched items) | 1.000 (3/3) |

Strategic-move classification (GT profiles → detector → moves; MV1 = same type + shared evidence):

| Mode | TP | FP | FN | Precision | Recall | F1 | Significance in accepted set | Exact | Trap violations |
|---|---|---|---|---|---|---|---|---|---|
| rules only | 9 | 0 | 0 | 1.000 | 1.000 | 1.000 | 0.889 | 0.778 | 0 |
| LLM + gate | 7 | 0 | 2 | 1 | 0.778 | 0.875 | 0.857 | 0.714 | 0 |

LLM + gate: proposals hidden by the gate 0; move-confidence calibration ECE 0.220, Brier 0.050 over 7 shown moves. (Rules-only ECE 0.236.)

### End to end (fixture server → collector → cleaner → hash → Gemini → validator → detector)

| Metric | Value |
|---|---|
| Pages rendered / attempted | 20/26 |
| Page status correct | 26/26 |
| JS-rendered pages with content | 4/4 |
| Validator rejections of real model outputs | 0 (of 16 attempts) |
| Extraction micro P / R / F1 | 0.968 / 0.989 / 0.979 |
| Price / period / currency accuracy | 1 / 1 / 1 |
| Model calls saved by hashing | 14/30 |
| Confidence calibration ECE / Brier | 0.045 / 0.049 (61 items, 3 wrong) |
| Hiring: open-role totals correct | 4/4; department counts exact 4; trend label 2/2 |
| Visual change (per page) P / R / F1 | 0.875 / 1 / 0.933 (threshold 0.5% of page area) |

Change detection end to end (same extractions):

| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| rule | 12 | 0 | 8 | 0.600 | 1 | 0.750 |
| hybrid | 12 | 0 | 3 | 0.800 | 1 | 0.889 |

“Rendered” means the fetch did not end in `collection_failure` or `robots_blocked`. The fixtures include pages that are blocked or failing on purpose, so rendered < attempted is expected; “status correct” is the pass/fail measure.

Mean time per page with a model call: 6719 ms (per-draw means 6620–6809; n = 16/16/16 pages per draw). Local fixture server, full pipeline, including any LLM-cache hits (485 in this run), so this is pipeline time and not pure API latency. LLM usage: {'api_calls': 87, 'cache_hits': 485, 'retries_429_503': 0}. Wall time 555.3 s.

> **Model choice.** Extraction used gemini-3.5-flash-lite and embeddings gemini-embedding-2: gemini-2.5-flash is retired for new keys (404), and every full flash model (3.5-3.8) returned 503 'high demand' on 2026-11-30; gemini-3.8-flash was probed again on 2026-12-01 and still returned 503. Re-run on another model with: backend/.venv/Scripts/python -m evaluation.evaluate --model <id> --embed-model <id>

## Findings for the Discussion section

> Some findings quote figures from the runs above (for example F8's 0.889 and 0.875). Re-check them whenever the runs are regenerated.

**F1 - Hybrid vs rule-only is a precision/recall trade-off, not a free win.** The semantic layer removes false alarms caused by rewording; rule-only flags every paraphrase as Modified. But embedding similarity is high for any two sentences about the same product, so a real repositioning can score above the 'Reworded' threshold and be masked (Stackpulse's value-proposition shift scored 0.88 in Sprint 1). **Design response:** strategic fields are never auto-hidden. A Reworded verdict on them goes to human review at low priority, with the similarity shown.

**F2 - Identity items must not be paired semantically.** Job titles embed close together ('Developer Advocate' vs 'Machine Learning Engineer': 0.75), which produced a bogus 'Modified' role. Open roles are now Added/Removed only.

**F3 - The development set is not blind.** F1 and F2 were decided after inspecting its results. Paper numbers come only from the blind set, which was frozen (SHA-256 manifest) before any Sprint 2 tuning.

**F4 - Calibration needs wrong answers.** The Sprint 1 fixtures were too easy (every item correct). Sprint 2 added hard tuning pages (a plan comparison table and a noisy solutions page), giving the first measurable ECE/Brier. Unconstrained weight tuning then collapsed onto one signal (retry = 1.0), so the grid now keeps every weight >= 0.1.

**F5 - Run-to-run variance and the R5 rule.** In Sprint 1, one draw copied every pricing-plan item into `features` (hybrid F1 0.71 vs 1.00 in another draw). Sprint 2 adds validator rule R5, which rejects and retries plan items copied into features and one excerpt reused across field groups. It also fixes the seed and sets temperature 0, and reports k >= 3 independent draws (draw index in the cache key) as mean (min-max).

**F6 - Zero range across draws (fixed seed).** With temperature 0 and seed 42 the three independent draws (each a fresh API call) returned identical outputs, so every reported range is zero. The range measures residual serving nondeterminism only; it is not evidence of robustness to prompt or sampling changes.

**F7 - Entity-resolution evidence is weak.** The same author wrote the entity-resolution rules and the blind connector mocks, so the 1.0 accuracy on the blind mocks shows the rules agree with their author's idea of ambiguity, not that they generalise. Real feeds are needed for an independent estimate.

**F8 - Rules beat the LLM on move detection here.** The deterministic rule engine scored F1 1.0 on both sets; the LLM proposer with the evidence gate scored 0.889 (blind) and 0.875 (dev), missing hiring and feature-removal moves that the rules catch. The gate never produced a false positive, but the LLM adds recall risk, not accuracy, on these fixtures. The rule engine remains the fallback and a strong baseline.

**F9 - Confidence weights were constrained.** Unconstrained Brier tuning on the tuning split collapsed onto a single signal (retry = 1.0, driven by 8 wrong items). The grid now requires every weight >= 0.1, giving evidence 0.1, match 0.1, retry 0.3, self 0.5. This is a design choice, not the unconstrained optimum.

**F10 - Known limitation: the cleaner keeps source line breaks inside a paragraph.** A formatting-only change that re-wraps text within a paragraph therefore changes the content hash. On the blind set, brightdock/changelog (markup and whitespace changed, same rendered text) hashed differently (hash stability 8/9) and cost one extra model call. This was known before the blind set was frozen and is deliberately left unfixed so the blind numbers stay valid; normalising whitespace inside paragraphs is future work.

