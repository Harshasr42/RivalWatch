# RivalWatch — Evaluation results

Generated **2026-11-30T17:55:45+00:00** · provider **gemini** · model `gemini-3.5-flash-lite` · embeddings `gemini-embedding-2` · prompt/schema `p1/s1`
Split: **development set (not blind)** (13 tracked fixture pages × before/after). Params source: tuned_params.json — reworded threshold 0.84, pair threshold 0.7, confidence weights {'evidence': 0.2, 'match': 0.4, 'retry': 0.15, 'self': 0.25}.
LLM usage: {'api_calls': 0, 'cache_hits': 151, 'retries_429_503': 0}. Wall time 68.5 s.

> Ground truth must be signed off in `GROUND_TRUTH_REVIEW.md` before these numbers are quoted.
> **DEVELOPMENT SET (NOT BLIND).** Detector design decisions (roles never paired; strategic fields never auto-hidden; tuned params loaded at startup) were made on 2026-11-30 AFTER inspecting results on this set, so it is no longer blind. Final paper numbers must come from the fresh blind held-out set planned for Sprint 2.
> **Model choice.** Extraction used gemini-3.5-flash-lite and embeddings gemini-embedding-2 because gemini-2.5-flash was retired for new keys (404) and every full flash model (3.5-3.8) returned 503 'high demand' during the 2026-11-30 session. Re-run on another model with: backend/.venv/Scripts/python -m evaluation.evaluate --model <id> --embed-model <id>
> Matching rules M1–M6 are documented in `evaluation/gt.py`.

## 1. Module-level (each component in isolation)

| Metric | Value |
|---|---|
| Validator: malformed outputs rejected | 11/11 |
| Validator: valid outputs falsely rejected | 0/3 |
| Cleaner hash stability (formatting/visual-only same hash, seeded changes different) | 12/12 |
| Page discovery P / R / F1 | 1.000 / 1.000 / 1.000 |

### Change detection on ground-truth profiles (detector alone)

| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| rule | 12 | 0 | 4 | 0.750 | 1.000 | 0.857 |
| hybrid | 11 | 1 | 0 | 1.000 | 0.917 | 0.957 |

## 2. End-to-end (fixture server → collector → cleaner → hash → Gemini → validator → detector)

| Metric | Value |
|---|---|
| Pages rendered / attempted | 20/26 |
| Page status correct (ok / unchanged / robots_blocked / collection_failure) | 26/26 |
| JS-rendered pages with content | 4/4 |
| Validator rejections of real model outputs | 0 (of 16 attempts) |
| Model calls saved by hashing | 14/30 (46.700%) |
| Mean time per page — with model call | 1380 ms |
| Mean time per page — unchanged (hash skip) | 1327 ms |

### Extraction per field

| Field | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| value_proposition | 3 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| target_market | 3 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| features | 31 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| pricing_tiers | 13 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| pricing_tiers.included | 33 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| open_roles | 9 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| **micro** | 92 | 0 | 0 | 1.000 | 1.000 | 1.000 |

Matched pricing tiers: 13 — price accuracy 1.000, period accuracy 1.000, currency accuracy 1.000.

### Change detection end-to-end: rule-only vs hybrid (same extractions)

| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| rule | 12 | 0 | 4 | 0.750 | 1.000 | 0.857 |
| hybrid | 12 | 0 | 0 | 1.000 | 1.000 | 1.000 |

Hybrid also routed 0 strategic-field 'Reworded' item(s) to the review queue at low priority; 0 missed change(s) were among them, so recall counting the low-priority queue is 1.000.

### Confidence calibration

59 extracted items, accuracy 1.000, ECE 0.000, Brier 0.000. Flagged low (<0.6): 0 (0 of them wrong; 0 wrong items in total).

| Confidence bin | n | Mean confidence | Accuracy |
|---|---|---|---|
| 0.8-1.0 | 59 | 1.000 | 1.000 |

## Findings for the Discussion section

**F1 - Hybrid vs rule-only is a precision/recall trade-off, not a free win.** The semantic layer removes false alarms from rewording (rule-only flags every paraphrase as Modified). But embedding similarity is high for any two sentences about the same product, so a real repositioning can score above the 'Reworded' threshold and be masked. In the live run, Stackpulse's value-proposition shift ('Observability for platform teams' -> 'AI incident response for SREs') scored 0.88 cosine similarity. **Design response:** strategic fields (value proposition, target market) are never auto-hidden; a Reworded verdict on them goes to human review at low priority with the similarity shown. That keeps the system assistive rather than autonomous.

**F2 - Identity items must not be paired semantically.** Job titles embed close together ('Developer Advocate' vs 'Machine Learning Engineer': 0.75), so pairing them produced a bogus 'Modified' role. Open roles are now Added/Removed only.

**F3 - The development set is no longer blind.** F1 and F2 were decided after inspecting held-out results, so that set is relabelled 'development set (not blind)'. Final paper numbers come only from a fresh blind set built in Sprint 2.

**F4 - The fixtures were too easy to measure calibration.** Every extracted item was correct, so confidence weights could not be tuned (one label class) and ECE = 0 is degenerate. Harder tuning pages are planned for Sprint 2.

**F5 - Run-to-run variance of the LLM dominates end-to-end numbers.** Three independent extraction draws on this development set (2026-11-30, gemini-3.5-flash-lite, temperature 0) gave hybrid end-to-end change detection of 10/2/1 (detected/missed/false alarms; F1 0.870, before the F1-F2 detector changes), 12/0/10 (F1 0.706) and 12/0/0 (F1 1.000). The bad draw copied every pricing-plan item on one page into `features` as well, causing 10 extraction false positives and 10 'Added feature' false alarms. The table above is the latest draw, frozen in the disk cache so re-runs are reproducible (0 model calls). It is NOT a mean. Sprint 2 will report k repeated draws as mean +/- range on the blind set.

## Not measured in Sprint 1

- move-classification accuracy
- entity-resolution accuracy
- duplicate-story removal
