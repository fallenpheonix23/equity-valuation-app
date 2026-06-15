"""Interactive command-line interface for the valuation engine.

Accepts a firm (ticker) from the user — as an argument or an interactive prompt
— builds the full report via the orchestrator, and prints every section to the
terminal. Optionally applies assumption overrides and writes Excel/PDF exports.

Examples::

    python -m app.cli AAPL
    python -m app.cli                       # prompts for a ticker
    python -m app.cli AAPL --wacc 0.08 --initial-growth 0.12
    python -m app.cli AAPL --excel out.xlsx --pdf out.pdf
    python -m app.cli AAPL --json           # raw JSON report instead

The rendering (``render_report``) is a pure function of the report object so it
can be unit-tested without network access.
"""

from __future__ import annotations

import argparse
import sys
from typing import Optional

from app.providers.base import TickerNotFound
from app.schema.report import AssumptionOverrides, ValuationReport
from app.valuation.orchestrator import build_valuation_report

_WIDTH = 78
_RULE = "=" * _WIDTH
_THIN = "-" * _WIDTH

_CURRENCY_SYMBOL = {"USD": "$", "INR": "₹", "GBP": "£", "EUR": "€"}
# Module-level currency symbol, set per report by render_report().
_SYM = "$"


def _cur_symbol(code: Optional[str]) -> str:
    if not code:
        return "$"
    return _CURRENCY_SYMBOL.get(code.upper(), code.upper() + " ")


# --- formatting helpers ----------------------------------------------------

def _money(v: Optional[float]) -> str:
    if v is None:
        return "n/a"
    a = abs(v)
    if a >= 1e12:
        return f"{_SYM}{v / 1e12:,.2f}T"
    if a >= 1e9:
        return f"{_SYM}{v / 1e9:,.1f}B"
    if a >= 1e6:
        return f"{_SYM}{v / 1e6:,.1f}M"
    return f"{_SYM}{v:,.0f}"


def _ps(v: Optional[float]) -> str:
    return f"{_SYM}{v:,.2f}" if v is not None else "n/a"


def _pct(v: Optional[float]) -> str:
    return f"{v:.2%}" if v is not None else "n/a"


def _num(v: Optional[float], nd: int = 2) -> str:
    return f"{v:.{nd}f}" if v is not None else "n/a"


def _header(title: str) -> list[str]:
    return ["", _RULE, title, _RULE]


def _section(title: str) -> list[str]:
    return ["", title, _THIN]


# --- per-section renderers -------------------------------------------------

def _render_overview(r: ValuationReport) -> list[str]:
    out = _header(f"{r.company_name or r.ticker}  ({r.ticker})")
    sc = r.sector_classification
    out.append(f"As of {r.as_of.strftime('%Y-%m-%d %H:%M UTC')}   currency: {r.currency}")
    if sc:
        out.append(f"Sector: {sc.sector_group.value}  (SIC {sc.sic} — {sc.sic_description or 'n/a'})")
    out.append(f"DCF status: {r.dcf_status}")
    return out


def _render_market(r: ValuationReport) -> list[str]:
    m = r.market
    if not m:
        return []
    out = _section("MARKET SNAPSHOT")
    out.append(f"  Price: {_ps(m.price)}    Market cap: {_money(m.market_cap)}    "
               f"Shares: {_money(m.shares_outstanding)}")
    out.append(f"  52-week range: {_ps(m.fifty_two_week_low)} – {_ps(m.fifty_two_week_high)}")
    b = m.beta
    out.append(f"  Beta (regression): {_num(b.beta)}  (R²={_num(b.r_squared)}, n={b.observations})")
    return out


def _render_assumptions(r: ValuationReport) -> list[str]:
    a = r.assumptions
    if not a:
        return _section("ASSUMPTIONS") + ["  (not computed — insufficient data)"]
    out = _section("COST-OF-CAPITAL ASSUMPTIONS")
    out.append(f"  Risk-free: {_pct(a.risk_free_rate)} ({a.risk_free_source})    "
               f"ERP: {_pct(a.equity_risk_premium)} ({a.erp_source})")
    out.append(f"  Tax — marginal: {_pct(a.marginal_tax_rate)}   effective: {_pct(a.effective_tax_rate)}")
    out.append(f"  Industry: {a.industry}   unlevered beta: {_num(a.unlevered_beta)}"
               + ("  [PLACEHOLDER data]" if a.unlevered_beta_is_placeholder else ""))
    coe = a.cost_of_equity
    out.append(f"  Beta used: {_num(coe.beta_used)} ({coe.beta_source})   "
               f"D/E(mkt): {_num(a.debt_to_equity)}")
    out.append(f"  Cost of equity: {_pct(coe.cost_of_equity)}   "
               f"(regression alt: {_pct(coe.cost_of_equity_regression)})")
    cod = a.cost_of_debt
    out.append(f"  Cost of debt: {_pct(cod.pre_tax_cost_of_debt)} pre-tax / "
               f"{_pct(cod.after_tax_cost_of_debt)} after-tax  [{cod.method}]")
    out.append(f"  WACC: {_pct(a.wacc.wacc)} computed → {_pct(a.wacc_used)} used")
    return out


def _render_dcf(r: ValuationReport) -> list[str]:
    if r.dcf is None:
        out = _section("DCF")
        out.append(f"  Not run / not applicable ({r.dcf_status}).")
        for s in r.alt_valuations:
            out.append(f"  • {s.method}: {s.status} — {s.reason}")
        return out
    d = r.dcf
    out = _section("DISCOUNTED CASH FLOW (FCFF)")
    out.append("  Year   Projected FCFF      PV of FCFF")
    for i, (f, pv) in enumerate(zip(d.projected_fcff, d.pv_fcff), start=1):
        out.append(f"   {i:>2}   {_money(f):>14}   {_money(pv):>14}")
    out.append(f"  PV explicit: {_money(d.pv_explicit_fcff)}   "
               f"PV terminal: {_money(d.pv_terminal_value)}  (TV {d.terminal_value_pct_of_ev:.0%} of EV)")
    out.append(f"  Enterprise value: {_money(d.enterprise_value)}   net debt: {_money(d.net_debt)}")
    out.append(f"  Equity value: {_money(d.equity_value)}   →  VALUE/SHARE: {_ps(d.value_per_share)}")
    return out


def _render_comps(r: ValuationReport) -> list[str]:
    c = r.comps
    if not c or not c.peers:
        return _section("COMPS") + ["  (no peers available)"]
    out = _section(f"COMPARABLE COMPANIES  (peers: {', '.join(p.ticker for p in c.peers)})")
    t = c.target_metrics
    if t:
        out.append(f"  Target multiples — P/E {_num(t.pe)}  EV/EBITDA {_num(t.ev_ebitda)}  "
                   f"EV/Sales {_num(t.ev_sales)}  P/B {_num(t.pb)}")
    out.append("  Multiple     n   median      implied/sh")
    implied = {iv.multiple: iv for iv in c.implied_values}
    for m, st in c.multiple_stats.items():
        iv = implied.get(m)
        ips = _ps(iv.implied_value_per_share) if (iv and iv.implied_value_per_share) else "n/a"
        out.append(f"  {m:<10} {st.n:>2}   {_num(st.median):>7}      {ips:>12}")
    if c.comps_value_base:
        out.append(f"  Comps range: {_ps(c.comps_value_low)} / base {_ps(c.comps_value_base)} "
                   f"/ {_ps(c.comps_value_high)}")
    return out


def _render_sensitivity(r: ValuationReport) -> list[str]:
    s = r.sensitivity
    if not s:
        return []
    out = _section("SENSITIVITY — value/share by WACC (rows) × terminal g (cols)")
    out.append("   WACC \\ g  " + "".join(f"{g:>8.2%}" for g in s.growth_axis))
    for wacc, row in zip(s.wacc_axis, s.matrix):
        cells = "".join((f"{c:>8.1f}" if c is not None else f"{'—':>8}") for c in row)
        out.append(f"   {wacc:>7.2%}  {cells}")
    return out


def _render_football(r: ValuationReport) -> list[str]:
    ff = r.football_field
    if not ff or not ff.bars:
        return []
    out = _section("FOOTBALL FIELD — low / base / high")
    for b in ff.bars:
        out.append(f"  {b.label:<16} {_ps(b.low):>10} / {_ps(b.base):>10} / {_ps(b.high):>10}")
    out.append(f"  overall: {_ps(ff.overall_low)} – {_ps(ff.overall_high)}   "
               f"current price: {_ps(ff.current_price)}")
    return out


def _render_confidence(r: ValuationReport) -> list[str]:
    c = r.confidence
    if not c:
        return []
    out = _section(f"CONFIDENCE: {c.score}/100   (threshold {c.threshold}, "
                   f"directional_only={c.directional_only})")
    for comp in c.components:
        note = f"  — {comp.note}" if comp.note else ""
        out.append(f"  {comp.name:<20} w={comp.weight:>2}  raw={comp.raw_score:.2f} → "
                   f"{comp.weighted_points:>4.1f}{note}")
    return out


def _render_target(r: ValuationReport) -> list[str]:
    pt = r.price_target
    out = _header("PRICE TARGET")
    if not pt:
        out.append("  Not available.")
        return out
    if pt.suppressed:
        out.append(f"  ⚠ SUPPRESSED — directional only ({pt.direction or 'indeterminate'})")
        if pt.note:
            out.append(f"  {pt.note}")
    else:
        up = f"  ({pt.upside_pct:+.1%} vs price)" if pt.upside_pct is not None else ""
        out.append(f"  TARGET: {_ps(pt.value_per_share)}{up}   →  {(pt.direction or '').upper()}")
        out.append(f"  Range: {_ps(pt.low)} – {_ps(pt.high)}   vs market {_ps(pt.market_price)}")
        out.append(f"  Method: {pt.method}")
    return out


def render_report(report: ValuationReport) -> str:
    """Render a full valuation report to a terminal-friendly string (pure)."""
    global _SYM
    _SYM = _cur_symbol(report.currency)
    lines: list[str] = []
    lines += _render_overview(report)
    lines += _render_market(report)
    lines += _render_assumptions(report)
    lines += _render_dcf(report)
    lines += _render_comps(report)
    lines += _render_sensitivity(report)
    lines += _render_football(report)
    lines += _render_confidence(report)
    lines += _render_target(report)
    if report.warnings:
        lines += _section("WARNINGS")
        lines += [f"  • {w}" for w in report.warnings]
    if report.errors:
        lines += _section("ERRORS")
        lines += [f"  • {e}" for e in report.errors]
    lines.append("")
    return "\n".join(lines)


# --- CLI plumbing ----------------------------------------------------------

def _overrides_from_args(args: argparse.Namespace) -> Optional[AssumptionOverrides]:
    fields = dict(
        risk_free_rate=args.rf,
        equity_risk_premium=args.erp,
        marginal_tax_rate=args.tax,
        beta=args.beta,
        wacc=args.wacc,
        initial_growth=args.initial_growth,
        terminal_growth=args.terminal_growth,
        projection_years=args.years,
    )
    fields = {k: v for k, v in fields.items() if v is not None}
    return AssumptionOverrides(**fields) if fields else None


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Generate a full equity valuation report for a firm (US-listed).",
    )
    p.add_argument("ticker", nargs="?", help="Ticker symbol (e.g. AAPL). Prompts if omitted.")
    p.add_argument("--json", action="store_true", help="Print the raw JSON report instead.")
    p.add_argument("--excel", metavar="PATH", help="Also write the .xlsx workbook to PATH.")
    p.add_argument("--pdf", metavar="PATH", help="Also write the one-page memo PDF to PATH.")
    # Assumption overrides (decimals; e.g. --wacc 0.085).
    p.add_argument("--rf", type=float, help="Override risk-free rate.")
    p.add_argument("--erp", type=float, help="Override equity risk premium.")
    p.add_argument("--tax", type=float, help="Override marginal tax rate.")
    p.add_argument("--beta", type=float, help="Override beta used in CAPM.")
    p.add_argument("--wacc", type=float, help="Override WACC.")
    p.add_argument("--initial-growth", type=float, help="Override year-1 FCFF growth.")
    p.add_argument("--terminal-growth", type=float, help="Override perpetuity growth.")
    p.add_argument("--years", type=int, help="Override projection horizon (years).")
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = _build_parser().parse_args(argv)

    ticker = args.ticker
    if not ticker:
        try:
            ticker = input("Enter a firm ticker (e.g. AAPL): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nAborted.")
            return 1
    if not ticker:
        print("No ticker provided.")
        return 1

    overrides = _overrides_from_args(args)
    print(f"\nBuilding valuation for {ticker.upper()} … (fetching EDGAR + market data)\n")
    try:
        report = build_valuation_report(ticker, overrides=overrides)
    except TickerNotFound as exc:
        print(f"Error: {exc}")
        return 2
    except Exception as exc:  # pragma: no cover - safety net
        print(f"Unexpected error building report: {exc}")
        return 3

    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        print(render_report(report))

    if args.excel:
        from app.export.excel import workbook_bytes
        with open(args.excel, "wb") as fh:
            fh.write(workbook_bytes(report))
        print(f"[exported] Excel workbook -> {args.excel}")
    if args.pdf:
        from app.export.pdf import build_memo_pdf
        with open(args.pdf, "wb") as fh:
            fh.write(build_memo_pdf(report))
        print(f"[exported] PDF memo -> {args.pdf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
