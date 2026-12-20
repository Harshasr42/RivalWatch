# RivalWatch

RivalWatch helps SaaS teams review changes to competitor pricing, features, and positioning. A change links back to a dated source snapshot, and proposed recommendations go to human review instead of being treated as approved conclusions.

**Start with the sandbox:** Follow the [local startup steps](#quick-start-local-development) and seed the demo workspace with `python -m rivalwatch.demo.seed` from `backend/`. Open a seeded pricing change, follow its citation, and find the recommendation in the review flow. The seeded data does not require Gemini calls; live extraction is separate.

**Evidence:** [CI workflow](.github/workflows/ci.yml) · [Evaluation notes](evaluation/BENCHMARK.md). The benchmark is not a published performance claim: its ground truth has not completed review.

---

## Key Capabilities

- **Public-source discovery:** Enter any competitor domain to automatically discover `robots.txt`-allowed sitemap pages (`/pricing`, `/features`, `/security`, `/enterprise`, `/docs`, `/changelog`), RSS/Atom feeds, and public ATS job boards (**Greenhouse**, **Lever**, **Ashby**). Respects `robots.txt` rules specifically for RivalWatch's user-agent without falsely blocking on `GPTBot` directives.
- **One-Click Browser Capture (`/browser-capture`):** Includes a Manifest V3 Chrome Extension, JavaScript bookmarklet, and in-app **Manual Snapshot** modal so users can push live rendered DOM from dynamic or restricted pages straight into the pipeline.
- **Global Multi-Currency Structured Extraction:** Uses **Gemini** + strict **Pydantic** schemas (with local JSON repair and retry-with-repair) to extract multi-currency pricing tiers (`USD`, `EUR`, `INR`, `GBP`, etc.), billing intervals, usage units, feature matrices, and positioning claims with verbatim quotes.
- **Hybrid Diff Engine:** Combines structural diffing with semantic classification (`added`, `removed`, `modified`, `reworded`), `before_snippet` / `after_snippet` comparisons, and rule-based `impact_severity` (`low`, `medium`, `high`, `critical`; a fixed rule table, not yet calibrated against labels).
- **Evidence Gate & Human-in-the-Loop Review:** Every strategic **Move**, **Battlecard**, **Briefing**, and **Positioning** claim must cite verified `Change` IDs and snapshot timestamps. Official-site changes are marked **`Verified`**, third-party news signals are flagged **`Downgraded`**, and new strategic Moves route to **`Pending`** human review by default.
- **Grounded "Ask RivalWatch" Q&A:** Answers competitive questions strictly from verified snapshots and changes with clickable inline citations (`[Competitor Pricing, YYYY-MM-DD]`), explicitly refusing to speculate when evidence is missing.
- **Interactive Sandbox (`SANDBOX` / `DEMO` Workspace):** Pre-seeded 13-week multi-competitor SaaS dataset that runs 100% offline with zero LLM API calls.

---

## Architecture Overview

```text
RivalWatch/
├── backend/                  # FastAPI, SQLAlchemy, Playwright/BS4 ingest, Gemini + Pydantic pipeline
│   ├── rivalwatch/
│   │   ├── ingest/           # Multi-lane connectors (web, RSS/changelog, ATS jobs, user snapshots) & discovery
│   │   ├── documents.py      # Unified RawDocument normalization bridge
│   │   ├── schema.py         # Strict Pydantic extraction schemas (s3 default, s4 adds pricing terms)
│   │   ├── change_detector.py# Hybrid rule + semantic diff engine
│   │   ├── evidence.py       # Evidence Gate & citation verification
│   │   ├── ask.py            # Grounded RAG Q&A with inline citations
│   │   └── api.py            # FastAPI presentation layer
│   └── tests/                # Pytest unit & integration suite
├── frontend/                 # Next.js 16 (App Router, TypeScript, Tailwind) dashboard
├── browser-capture/          # Chrome Manifest V3 extension + bookmarklet for 1-click page capture
├── evaluation/               # Frozen blind held-out dataset & 3-run benchmark harness
├── start.cmd / start.ps1     # One-command local launcher
└── README.md
```

---

## Quick Start (Local Development)

### Prerequisites
- **Python 3.11+**
- **Node.js 20+** and **npm**
- A **Google Gemini API key** for live extraction and `Ask RivalWatch`; not needed for the seeded sandbox.

### 1. Configure Environment Variables
Copy `.env.example` to `.env` in the repository root (`RivalWatch/.env`). For a sandbox walkthrough, leave the Gemini key blank. Configure keys only for the live features you plan to use:

```env
GEMINI_API_KEY=your_gemini_api_key_here
# 16+ random characters: python -c "import secrets; print(secrets.token_urlsafe(24))"
CAPTURE_TOKEN=
# Optional, for any deployment: protects the whole API. The UI's server-side proxy sends it; browsers never see it.
API_TOKEN=
```

The UI talks to the API through its own `/rw-api/*` proxy (`frontend/proxy.ts`), so only the Next.js app needs to be
reachable by users. Every other setting is documented in `.env.example`.

### 2. One-Command Launch (Windows)
From the repository root:

```powershell
.\start.cmd
```

Or start the backend and frontend manually in two terminals:

#### Terminal 1 — Backend (Port `8000`)
```bash
cd backend
python -m venv .venv

# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e .
playwright install chromium

# Optional: seed the offline 13-week Sandbox workspace (0 API calls)
python -m rivalwatch.demo.seed

# Start FastAPI server (no --reload: Playwright runs in worker threads, which --reload breaks on Windows)
uvicorn rivalwatch.main:app --host 127.0.0.1 --port 8000
```

#### Terminal 2 — Frontend (Port `3000`)
```bash
cd frontend
npm install
npm run dev
```

Open **[http://localhost:3000](http://localhost:3000)** in your browser.

---

## Running in Production (Local, Single Machine)
RivalWatch is built to run on one machine. Docker and database migrations were left out on purpose.
- **Faster UI:** `start.cmd` uses `next dev`. For daily use, build once and serve the optimised app:
  `cd frontend && npm run build && npm start`. Pages respond about 3x faster (~60 ms vs ~200 ms).
- **Database:** SQLite in `data/` by default. `DATABASE_URL` accepts Postgres, but no test or CI job runs on Postgres yet.
- **Schedules** are stored in the database, so they survive a restart. A run missed while the app was off runs once on start.
- **Safety:** `ALLOWED_ORIGINS` (CORS), `API_TOKEN` (whole API), and `RATE_LIMIT_PER_MIN` (writes per IP per minute, default 120, `0` turns it off).
- **Health:** `GET /health` returns 503 if the database is unreachable.
- **CI:** `.github/workflows/ci.yml` runs pytest, ruff, tsc, eslint and `next build` on every push.

## Using the One-Click Browser Capture Extension

1. Open Chrome and navigate to `chrome://extensions/`.
2. Enable **Developer mode** (top right).
3. Click **Load unpacked** and select the `browser-capture/extension` folder.
4. Pin **RivalWatch Capture** to your toolbar, open **Options**, and enter:
   - **API URL:** `http://127.0.0.1:8000`
   - **Capture token:** the same `CAPTURE_TOKEN` set in your `.env` file
5. Visit any competitor page in Chrome and click **Send to RivalWatch** to push the rendered DOM into your pipeline.

---

## Testing & Evaluation Benchmark

### Run Backend Tests & Linter
```bash
cd backend
pytest -q
ruff check .
```

### Run the 3-Run Blind Held-Out Benchmark
Verifies dataset SHA-256 hashes (zero live network calls during evaluation) and executes 3 independent runs reporting mean and min–max ranges.
Run these **from the repository root** (`evaluation/` is not inside `backend/`), with the backend venv's Python:

```bash
# Offline smoke check (zero API calls):
backend/.venv/Scripts/python -m evaluation.run_benchmark --provider fake

# Full evaluation with Gemini (writes evaluation/BENCHMARK.md):
backend/.venv/Scripts/python -m evaluation.run_benchmark --provider gemini
```
