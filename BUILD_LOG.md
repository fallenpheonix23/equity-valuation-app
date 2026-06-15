# Build Log — Equity Valuation Report Generator

A record of how this project was built: an incremental, verify-after-each-step
backend, followed by a CLI, a browser dashboard, and multi-region (US + India)
support. Each step was confirmed before moving on; the final suite is **69 tests
passing**.

---

## Environment setup
- Target was Python 3.11+; the machine only had system Python 3.9, so **Python
  3.12.10** was installed (official python.org universal2 installer) and a
  virtualenv created at `.venv`.
- All dependencies are free and need no API keys (FastAPI, httpx, pydantic v2,
  yfinance, pandas/numpy, openpyxl, reportlab, pytest).

## Step 1 — Skeleton + FastAPI + `/health`
Project tree (`app/` with documented package stubs), `requirements.txt`,
`README.md`, config via Pydantic Settings (EDGAR User-Agent, cache dir,
confidence threshold). Verified: `pytest` green, live `GET /health` returns
`{"status":"ok",...}`.

## Step 2 — EdgarProvider + NormalizedFinancials
- `DataProvider` abstract interface; `EdgarProvider` resolves CIK and pulls SEC
  EDGAR `companyfacts`, with a descriptive User-Agent, client-side throttling
  (<10 req/s), 24h disk cache, and stale-cache fallback on network errors.
- `NormalizedFinancials` (currency-aware): every line item `Optional[float]` —
  absent data is `None` and recorded in `missing`, **never defaulted to 0** —
  with per-period provenance (which us-gaap tag each value came from).
- Verified on AAPL FY2025: revenue $416.2B, net income $112.0B, total debt
  $90.7B — matches actuals. **Bug found & fixed:** fiscal-year labels were taken
  from EDGAR's `fy` (the *filing* year), mislabeling restated comparatives; now
  labeled by period-end year.

## Step 3 — YFinanceProvider + computed beta
- Market price, shares, 52-week range; beta **computed** by OLS regression of 5y
  monthly returns vs `^GSPC` (R², n reported) — not yfinance's beta field.
- Verified AAPL: β≈1.09 (R²=0.49, n=59).

## Step 4 — WACC + FCFF DCF + terminal value (with hand-checked tests)
- Damodaran CSV loader (auto-creates clearly-marked PLACEHOLDER CSVs, flags
  placeholder usage); CAPM (bottom-up relevered beta default, regression beta
  reported alongside); cost of debt (effective → synthetic-rating → default
  spread, method tagged); market-value-weighted WACC; Gordon-Growth terminal
  value (rejects g ≥ WACC); FCFF DCF → EV/equity/per-share.
- Unit tests assert hand-computed numbers (relever 1.375, CAPM 0.095, WACC
  0.0835, TV 1275, FCFF 325, full DCF $11.41/sh, …). AAPL end-to-end: WACC 9.35%,
  the `default_spread_proxy` path correctly triggered (Apple reports no interest
  expense).

## Step 5 — Comps + confidence + sector router
- **Comps (universal layer):** P/E, EV/EBITDA, EV/Sales, P/B; peer-median implied
  values; non-positive denominators excluded.
- **Sector router:** banks/insurers/REITs → `DCF_NOT_APPLICABLE` + reason + alt
  method; pre-revenue / persistently-negative-FCF → low confidence. Honest
  DDM / P-B-vs-ROE / NAV-P-FFO stubs (never faked).
- **Confidence:** 0–100 weighted data-completeness score; below threshold (60)
  the precise target is suppressed in favor of a directional call.

## Step 6 — Orchestrator + `/valuation`
`build_valuation_report()` wires fetch → classify → cost of capital → DCF
(conditional) → comps (universal) → confidence → gated price target, defensive
at every stage. `GET /valuation/{ticker}` and `POST /valuation` (assumption
overrides); 404 on unknown ticker; thin data degrades gracefully.

## Step 7 — Sensitivity grid + football field
- N×M WACC × terminal-growth value-per-share matrix (frontend-heatmap ready;
  invalid `g ≥ WACC` cells are null).
- Football field: low/base/high bars for DCF, each comp multiple (peer
  min/median/max), and the 52-week range.

## Step 8 — Excel + PDF export
- `GET /export/excel/{ticker}` → multi-sheet workbook (Summary, Assumptions, DCF,
  Comps, Sensitivity with heatmap color scale, Football Field, Financials).
- `GET /export/pdf/{ticker}` → one-page reportlab memo (recommendation banner,
  key facts, football-field chart, disclaimers).

## Add-on — Interactive CLI
`python -m app.cli AAPL` (or a prompt) prints the full report; supports
assumption overrides and `--excel/--pdf/--json`. Pure `render_report()` is unit-
tested.

## Add-on — Local browser dashboard
A self-contained single-page UI served at `/` (no separate frontend build): a
ticker box that calls `/valuation/{ticker}` and renders the recommendation hero
with a valuation-range strip, KPI cards, assumptions, DCF (with EV split bar),
comps, a colored sensitivity heatmap, the football field, and a circular
confidence gauge — plus Excel/PDF download buttons. Launch with `python run.py`
(opens the browser automatically). Rendering was verified by executing the page
JS against real report JSON via macOS JavaScriptCore.

## Add-on — Multi-region: India (NSE / BSE)
- The ticker suffix selects the region: `.NS` → NSE, `.BO` → BSE, else US.
- Non-US fundamentals come from a new `YFinanceFundamentalsProvider` (same
  normalized schema; the engine is untouched), with India's `^NSEI`/`^BSESN`
  beta index, INR currency, and Damodaran India ERP/tax.
- **Cross-currency handling:** firms that report statements in a different
  currency than their listing (e.g. Infosys reports USD, trades in INR) have
  their statements FX-converted to the price currency so per-share value is
  comparable to price.
- Currency symbols (₹/$/£/€) flow through the dashboard, CLI, and PDF.
- Verified live: INFY.NS (₹, WACC 13.3%, DCF ₹846 vs ₹1,117 price, Indian comp
  peers) and 500325.BO (BSE, with `.info` shares fallback + book-equity WACC
  weighting when market cap is missing).

---

## Design principles upheld throughout
1. **Never fabricate missing data** — absent values are `None`, flagged, and
   propagated into the confidence score.
2. **Comps are universal; DCF is conditional** — comps run for everyone; a
   standard FCFF DCF only where the company type supports it.
3. **Sector routing** — financials/REITs get `DCF_NOT_APPLICABLE` + alternatives.
4. **Confidence gating** — below 60/100 the precise price target is suppressed.

## Known limitations / TODOs
- Damodaran datasets are **placeholders** (`data/damodaran/*.csv`) — swap in real
  exports to raise confidence and sharpen WACC.
- Auto peer-selection (peers are a hardcoded registry today).
- DDM / P-B-vs-ROE / NAV-P-FFO models for financials & REITs (currently stubs).
- Driver-based projection (margins override is accepted but not yet applied).
- Live risk-free for India (currently a default 10Y proxy; FRED/RBI adapter TODO).
- yfinance data for BSE numeric codes is thinner than NSE — prefer `.NS`.
