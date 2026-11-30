# RivalWatch — Evaluation results

Generated **2026-11-30T17:35:38+00:00** · provider **gemini** · model `gemini-3.5-flash-lite` · embeddings `gemini-embedding-2` · prompt/schema `p1/s1`
Split: **heldout** (13 tracked fixture pages × before/after). Params source: tuned_params.json — reworded threshold 0.84, pair threshold 0.7, confidence weights {'evidence': 0.2, 'match': 0.4, 'retry': 0.15, 'self': 0.25}.
LLM usage: {'api_calls': 24, 'cache_hits': 92, 'retries_429_503': 0}. Wall time 170.5 s.

> Ground truth must be signed off in `GROUND_TRUTH_REVIEW.md` before these numbers are quoted.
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
| hybrid | 9 | 3 | 1 | 0.900 | 0.750 | 0.818 |

## 2. End-to-end (fixture server → collector → cleaner → hash → Gemini → validator → detector)

| Metric | Value |
|---|---|
| Pages rendered / attempted | 20/26 |
| Page status correct (ok / unchanged / robots_blocked / collection_failure) | 26/26 |
| JS-rendered pages with content | 4/4 |
| Validator rejections of real model outputs | 0 (of 16 attempts) |
| Model calls saved by hashing | 14/30 (46.700%) |
| Mean time per page — with model call | 6291 ms |
| Mean time per page — unchanged (hash skip) | 1274 ms |

### Extraction per field

| Field | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| value_proposition | 3 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| target_market | 3 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| features | 29 | 0 | 2 | 1.000 | 0.935 | 0.967 |
| pricing_tiers | 13 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| pricing_tiers.included | 33 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| open_roles | 9 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| **micro** | 90 | 0 | 2 | 1.000 | 0.978 | 0.989 |

Matched pricing tiers: 13 — price accuracy 1.000, period accuracy 1.000, currency accuracy 1.000.

### Change detection end-to-end: rule-only vs hybrid (same extractions)

| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| rule | 12 | 0 | 4 | 0.750 | 1.000 | 0.857 |
| hybrid | 10 | 2 | 1 | 0.909 | 0.833 | 0.870 |

### Confidence calibration

57 extracted items, accuracy 1.000, ECE 0.000, Brier 0.000. Flagged low (<0.6): 0 (0 of them wrong; 0 wrong items in total).

| Confidence bin | n | Mean confidence | Accuracy |
|---|---|---|---|
| 0.8-1.0 | 57 | 1.000 | 1.000 |

## Not measured in Sprint 1

- move-classification accuracy
- entity-resolution accuracy
- duplicate-story removal
