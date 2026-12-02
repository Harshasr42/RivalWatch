# RivalWatch — Blind held-out benchmark

> **SMOKE RUN — NOT FOR THE PAPER.** FakeLLM (ground-truth oracle) numbers never count.

Generated **2026-12-02T13:24:08+00:00** · provider **fake** · model `fake-llm` · embeddings `fake-hash-embed` · prompt/schema `p3/s2` · **3 independent runs** · for_paper **False**
Split: **blind held-out set** (13 pages). Manifest verified at 2026-12-02T13:21:26+00:00.
> Authored and frozen (fixtures/blind/MANIFEST.sha256, verified before this run) on 2026-12-01 before any Sprint 2 tuning; never used for tuning or design decisions. Caveat: written by the same team/agent that built the system, so it is blind to tuning, not independent of the authors.

| Metric | Mean | Min–Max | Run 1 | Run 2 | Run 3 |
|---|---|---|---|---|---|
| Extraction micro precision | 0.969 | 0.969–0.969 | 0.969 | 0.969 | 0.969 |
| Extraction micro recall | 0.880 | 0.880–0.880 | 0.880 | 0.880 | 0.880 |
| Extraction micro f1 | 0.922 | 0.922–0.922 | 0.922 | 0.922 | 0.922 |
| Diff classification accuracy (overall) | 0.895 | 0.895–0.895 | 0.895 | 0.895 | 0.895 |
| Diff accuracy — added (n=12) | 0.917 | 0.917–0.917 | 0.917 | 0.917 | 0.917 |
| Diff accuracy — removed (n=4) | 1 | 1–1 | 1 | 1 | 1 |
| Diff accuracy — modified (n=3) | 0.667 | 0.667–0.667 | 0.667 | 0.667 | 0.667 |
| Diff accuracy — reworded (n=0) | — | — | — | — | — |
| Evidence Gate citation validity | — | — | — | — | — |
| Evidence Gate moves fully cited | — | — | — | — | — |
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

| Reviewer | Date | Approved | Notes |
|---|---|---|---|
|  |  | ☐ |  |
|  |  | ☐ |  |
|  |  | ☐ |  |

