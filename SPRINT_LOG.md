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
