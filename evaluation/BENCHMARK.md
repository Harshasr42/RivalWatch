# RivalWatch — Blind held-out benchmark

> **Status: not yet quotable in the paper.** `for_paper` below only means the numbers came from a real model run rather than a smoke test; it does not mean ground truth is signed off. Sign-off: 0 of 3 reviewers, 0 of 35 per-page rows reviewed (`GROUND_TRUTH_REVIEW.md`).

Generated **2026-12-02T14:21:36+00:00** · provider **gemini** · model `gemini-3.5-flash-lite` · embeddings `gemini-embedding-2` · prompt/schema `p3/s2` · **3 independent runs** · for_paper **True**
Split: **blind held-out set** (13 pages). Manifest verified at 2026-12-02T14:18:41+00:00.
> Authored and frozen (fixtures/blind/MANIFEST.sha256, verified before this run) on 2026-12-01 before any Sprint 2 tuning; never used for tuning or design decisions. Caveat: written by the same team/agent that built the system, so it is blind to tuning, not independent of the authors.

| Metric | Mean | Min–Max | Run 1 | Run 2 | Run 3 |
|---|---|---|---|---|---|
| Extraction micro precision | 0.842 | 0.842–0.842 | 0.842 | 0.842 | 0.842 |
| Extraction micro recall | 0.935 | 0.935–0.935 | 0.935 | 0.935 | 0.935 |
| Extraction micro f1 | 0.886 | 0.886–0.886 | 0.886 | 0.886 | 0.886 |
| Diff classification accuracy (overall) | 0.947 | 0.947–0.947 | 0.947 | 0.947 | 0.947 |
| Diff accuracy — added (n=12) | 1 | 1–1 | 1 | 1 | 1 |
| Diff accuracy — removed (n=4) | 1 | 1–1 | 1 | 1 | 1 |
| Diff accuracy — modified (n=3) | 0.667 | 0.667–0.667 | 0.667 | 0.667 | 0.667 |
| Diff accuracy — reworded (n=0) | — | — | — | — | — |
| Evidence Gate citation validity | 1 | 1–1 | 1 | 1 | 1 |
| Evidence Gate moves fully cited | 1 | 1–1 | 1 | 1 | 1 |
| Evidence Gate proposals hidden | 0 | 0–0 | 0 | 0 | 0 |
| Lane coverage — careers | 1 | 1–1 | 1 | 1 | 1 |
| Lane coverage — changelog | 0.750 | 0.750–0.750 | 0.750 | 0.750 | 0.750 |
| Lane coverage — features | 1 | 1–1 | 1 | 1 | 1 |
| Lane coverage — home | 1 | 1–1 | 1 | 1 | 1 |
| Lane coverage — other | 1 | 1–1 | 1 | 1 | 1 |
| Lane coverage — pricing | 1 | 1–1 | 1 | 1 | 1 |
| Lanes with ≥1 correct fetch | 6 | 6–6 | 6 | 6 | 6 |

Diff accuracy: type of the matched detected change (same field + M6 key) vs GT type; classes with no GT support show —. Citation validity: MoveEvidence rows resolving to a real change/external record.

## Ground-truth sign-off

0 of 3 reviewers have signed. Sign-off is recorded only in `GROUND_TRUTH_REVIEW.md`; this file does not record it.

