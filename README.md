# Equity Valuation Report Generator

> 🚀 **Want it live (free, always-on)?** Follow **[`STEP_BY_STEP.md`](STEP_BY_STEP.md)**
> — a beginner-friendly guide to push this to GitHub and deploy it to Koyeb.

Full-stack (FastAPI) app for a semi-universal, projection-driven equity valuation
report generator. **US-listed equities plus India (NSE `.NS` / BSE `.BO`).** A
self-contained browser dashboard is served at `/` (a separate React frontend
may consume these endpoints later).

Given a ticker it produces (across the incremental build) a projection-driven
model, an FCFF DCF with a Gordon-Growth terminal value, comparable-company
analysis, a 2D WACC×terminal-growth sensitivity grid, football-field ranges,
and a one-page investment-memo payload — exportable to Excel and PDF.

**See it in action:** [`samples/`](samples/) holds real outputs (CLI report,
JSON, Excel, PDF) for AAPL and INFY.NS. **How it was built:**
[`BUILD_LOG.md`](BUILD_LOG.md) records each step and what was verified.

## Core design principles

1. **Never fabricate missing data.** Absent line items are marked missing and
   propagated into a 0–100 confidence score — never silently defaulted to 0.
2. **Comps are universal; DCF is conditional.** Comps run for every company;
   a standard FCFF DCF runs only when the company type supports it.
3. **Sector routing.** Banks/insurers and REITs do not get a standard FCFF DCF
   (returns `DCF_NOT_APPLICABLE` with a reason); pre-revenue / persistently
   negative-FCF names are flagged low-confidence.
4. **Confidence gating.** Below the threshold (default 60) the precise price
   target is suppressed in favor of a `directional only` flag.

## Requirements

- **Python 3.11+** (developed and verified on 3.12.10)

## Setup

```bash
cd equity-valuation
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

## Frontend / Local app (browser dashboard) — easiest

**This repo includes a frontend**, not just the API. The UI is a self-contained
single-page dashboard at [`app/web/index.html`](app/web/index.html) (vanilla
HTML/CSS/JS — no build step) that the FastAPI backend serves at `/`. It calls the
`/valuation/{ticker}` endpoint and renders the recommendation hero (with a
valuation-range strip), KPI cards, cost-of-capital assumptions, the DCF (with an
enterprise-value split bar), comps, a colored WACC × growth sensitivity heatmap,
the football field, and a circular confidence gauge — plus Excel/PDF download
buttons. Currency-aware (₹/$/£/€).

One command starts the server and opens the dashboard in your browser:

```bash
python run.py                 # serves http://127.0.0.1:8000 and opens it
python run.py --port 8080     # custom port
python run.py --no-browser    # don't auto-open
```

The dashboard is a single self-contained page served at `/` by the API itself
(no separate frontend build). It calls the same `/valuation/{ticker}` endpoint.

## CLI (interactive)

Generate a full report for a firm straight from the terminal — accepts a ticker
as an argument or prompts for one:

```bash
python -m app.cli AAPL                 # full report to stdout
python -m app.cli                      # prompts: "Enter a firm ticker"
python -m app.cli AAPL --wacc 0.08 --initial-growth 0.12   # assumption overrides
python -m app.cli AAPL --excel out.xlsx --pdf out.pdf       # also write exports
python -m app.cli AAPL --json          # raw JSON instead of formatted text
```

Override flags: `--rf --erp --tax --beta --wacc --initial-growth
--terminal-growth --years` (all decimals, e.g. `--rf 0.045`).

## Run (API server)

```bash
uvicorn app.main:app --reload
```

Then:

- Health check: <http://127.0.0.1:8000/health>
- Interactive API docs: <http://127.0.0.1:8000/docs>

```bash
curl http://127.0.0.1:8000/health
# {"status":"ok","service":"equity-valuation-api","version":"0.1.0","python":"3.12.10"}

# Full report (computed assumptions)
curl http://127.0.0.1:8000/valuation/AAPL

# With assumption overrides
curl -X POST http://127.0.0.1:8000/valuation -H 'Content-Type: application/json' \
  -d '{"ticker":"AAPL","overrides":{"wacc":0.08,"initial_growth":0.12,"terminal_growth":0.03}}'

# Exports
curl -OJ http://127.0.0.1:8000/export/excel/AAPL   # -> AAPL_valuation.xlsx
curl -OJ http://127.0.0.1:8000/export/pdf/AAPL     # -> AAPL_memo.pdf
```

## Deploy (always-on, one service — no downtime)

The app serves **both the dashboard and the API**, so deploy it as a **single
container** to a host whose free tier stays always-on (avoids Render-style sleep).
A `Dockerfile` is included, so the same image runs anywhere.

**Recommended: [Koyeb](https://www.koyeb.com)** (free, always-on, no card):
connect the GitHub repo → it detects the Dockerfile → set
`EVR_EDGAR_USER_AGENT` → deploy. Your live dashboard is the Koyeb URL.
**Alternative: Fly.io** (`fly.toml` included, pinned to no auto-stop).

**Full walkthrough → [`DEPLOY.md`](DEPLOY.md).** Local sanity check:

```bash
docker build -t equity-valuation . && docker run -p 8000:8000 equity-valuation
```

> Why not Netlify? It can't run Python/Java — only static sites + JS/Go functions.
> The downtime issue is about the *host*, not the language, so we keep the tested
> Python app and just host it where it won't sleep. (`netlify.toml` is still in the
> repo if you ever want the frontend on Netlify with a separately-hosted API.)

For local use you don't need any of this — `python run.py` serves it at :8000.

## Tests

```bash
pytest -q
```

## Configuration

Settings live in `app/config.py` (Pydantic Settings). Override via environment
variables prefixed `EVR_`, or a `.env` file in the project root. Notable:

| Setting | Env var | Default | Purpose |
|---|---|---|---|
| `edgar_user_agent` | `EVR_EDGAR_USER_AGENT` | descriptive UA string | **Required** by SEC fair-access policy |
| `confidence_threshold` | `EVR_CONFIDENCE_THRESHOLD` | `60` | Below this, suppress precise price target |

> Set your own contact in `edgar_user_agent` before any real EDGAR use.

## Project layout

```
app/
  api/          routes.py            # HTTP endpoints (step 1: /health)
  providers/    base, edgar, yfinance_provider   # DataProvider adapters (steps 2-3)
  schema/       normalized.py        # currency-aware Pydantic contract (step 2)
  assumptions/  damodaran, capm, wacc            # cost-of-capital inputs (step 4)
  engine/       sector_router, projections, fcff_dcf, terminal_value,
                comps, sensitivity, football_field, confidence   # (steps 4,5,7)
  valuation/    orchestrator.py      # assembles the full report (step 6)
  export/       excel.py, pdf.py     # .xlsx / 1-page PDF (step 8)
  web/          index.html           # FRONTEND: served single-page dashboard
  cli.py                             # interactive terminal UI
  config.py     main.py
run.py                               # one-command launcher (server + browser)
data/damodaran/                      # bundled static CSVs (added in step 4)
tests/
```

## Markets / regions

| Region | Tickers | Fundamentals | Beta index | Currency | Risk-free |
|---|---|---|---|---|---|
| US | `AAPL`, `MSFT`, … | SEC EDGAR | `^GSPC` | USD | `^TNX` (live) |
| India — NSE | `RELIANCE.NS`, `INFY.NS` | yfinance | `^NSEI` | INR | default proxy* |
| India — BSE | `500325.BO` | yfinance | `^BSESN` | INR | default proxy* |

The region is inferred from the ticker suffix (`.NS` / `.BO` → India). Non-US
fundamentals come from yfinance instead of EDGAR (less granular, so confidence
is usually lower). When a company reports statements in a different currency
than its listing (e.g. Infosys reports USD, trades in INR), the statements are
FX-converted to the price currency so per-share value is comparable to price.

*India risk-free uses a default 10Y G-Sec proxy (no free, no-key live source
wired in yet — override via `--rf` / the API; FRED/RBI adapter is a TODO).
Indian ERP/tax come from the Damodaran India rows.

> Prefer the **NSE (`.NS`)** form for Indian companies — yfinance data
> (shares outstanding, currency) is more complete than for BSE numeric codes
> (`.BO`), which can under-report shares and thus market cap.

## Data sources (v1 — all free, no API keys)

- **SEC EDGAR companyfacts** for fundamentals (descriptive User-Agent required,
  ≤10 req/sec, responses cached on disk).
- **yfinance** for market price, shares outstanding, price history; beta is
  computed by regressing 5y monthly returns vs `^GSPC` (yfinance's beta field
  is not trusted).
- **Damodaran static CSVs** in `data/damodaran/` for industry unlevered betas,
  equity risk premium, and marginal tax rate by country.
- **Risk-free rate**: 10Y Treasury via `^TNX` (a FRED adapter is stubbed for later).

## Build status

Incremental — built and verified one step at a time.

- [x] **1. Skeleton + FastAPI app + `/health` + requirements + README**
- [x] **2. EdgarProvider + NormalizedFinancials (AAPL end-to-end)**
- [x] **3. YFinanceProvider (market data + computed beta)**
- [x] **4. WACC + FCFF DCF + terminal value (+ unit tests)**
- [x] **5. Comps engine + confidence scoring + sector router**
- [x] **6. `GET /valuation/{ticker}` + `POST /valuation` assembled report**
- [x] **7. Sensitivity grid + football-field payload**
- [x] **8. Excel + PDF export endpoints**

All 8 build steps complete. 55 tests passing.
```
