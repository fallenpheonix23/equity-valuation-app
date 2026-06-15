"""Excel export: a multi-sheet workbook from a :class:`ValuationReport`.

Sheets: Summary, Assumptions, DCF, Comps, Sensitivity (with a heatmap color
scale), Football Field, Financials. Every section degrades gracefully when its
data is missing (thin ticker) — cells say so rather than erroring.
"""

from __future__ import annotations

from io import BytesIO
from typing import Optional

from openpyxl import Workbook
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.schema.report import ValuationReport

_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill("solid", fgColor="1F3864")
_TITLE_FONT = Font(bold=True, size=14)
_BOLD = Font(bold=True)
_MONEY = "#,##0"
_PCT = "0.00%"
_NUM2 = "#,##0.00"


def _title(ws: Worksheet, text: str) -> None:
    c = ws.cell(row=1, column=1, value=text)
    c.font = _TITLE_FONT


def _header_row(ws: Worksheet, row: int, headers: list[str]) -> None:
    for col, h in enumerate(headers, start=1):
        c = ws.cell(row=row, column=col, value=h)
        c.font = _HEADER_FONT
        c.fill = _HEADER_FILL
        c.alignment = Alignment(horizontal="center")


def _kv(ws: Worksheet, row: int, key: str, value, fmt: Optional[str] = None) -> int:
    ws.cell(row=row, column=1, value=key).font = _BOLD
    c = ws.cell(row=row, column=2, value=value)
    if fmt and isinstance(value, (int, float)):
        c.number_format = fmt
    return row + 1


def _autosize(ws: Worksheet, widths: dict[int, int]) -> None:
    for col, width in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = width


def _summary_sheet(wb: Workbook, r: ValuationReport) -> None:
    ws = wb.active
    ws.title = "Summary"
    _title(ws, f"{r.company_name or r.ticker} ({r.ticker}) — Valuation Summary")
    row = 3
    row = _kv(ws, row, "Generated (UTC)", r.as_of.strftime("%Y-%m-%d %H:%M"))
    row = _kv(ws, row, "Currency", r.currency)
    if r.sector_classification:
        row = _kv(ws, row, "Sector group", r.sector_classification.sector_group.value)
        row = _kv(ws, row, "SIC", r.sector_classification.sic)
    row = _kv(ws, row, "DCF status", r.dcf_status)
    if r.market:
        row = _kv(ws, row, "Current price", r.market.price, _NUM2)
        row = _kv(ws, row, "Market cap", r.market.market_cap, _MONEY)

    row += 1
    pt = r.price_target
    ws.cell(row=row, column=1, value="PRICE TARGET").font = _BOLD
    row += 1
    if pt and pt.suppressed:
        row = _kv(ws, row, "Value/share", "SUPPRESSED (directional only)")
        row = _kv(ws, row, "Direction", pt.direction or "n/a")
        if pt.note:
            row = _kv(ws, row, "Note", pt.note)
    elif pt:
        row = _kv(ws, row, "Value/share", pt.value_per_share, _NUM2)
        row = _kv(ws, row, "Range low/high", f"{pt.low:,.2f} – {pt.high:,.2f}" if pt.low else "n/a")
        row = _kv(ws, row, "Direction", pt.direction or "n/a")
        if pt.upside_pct is not None:
            row = _kv(ws, row, "Upside vs price", pt.upside_pct, _PCT)
        row = _kv(ws, row, "Method", pt.method)

    row += 1
    if r.confidence:
        row = _kv(ws, row, "Confidence (0-100)", r.confidence.score)
        row = _kv(ws, row, "Directional only?", "YES" if r.confidence.directional_only else "no")

    if r.warnings:
        row += 1
        ws.cell(row=row, column=1, value="Warnings").font = _BOLD
        row += 1
        for w in r.warnings:
            ws.cell(row=row, column=1, value=f"• {w}")
            row += 1
    _autosize(ws, {1: 24, 2: 40})


def _assumptions_sheet(wb: Workbook, r: ValuationReport) -> None:
    ws = wb.create_sheet("Assumptions")
    _title(ws, "Cost of Capital Assumptions")
    a = r.assumptions
    if a is None:
        ws.cell(row=3, column=1, value="No assumptions computed (insufficient data).")
        return
    row = 3
    row = _kv(ws, row, "Risk-free rate", a.risk_free_rate, _PCT)
    row = _kv(ws, row, "  source", a.risk_free_source)
    row = _kv(ws, row, "Equity risk premium", a.equity_risk_premium, _PCT)
    row = _kv(ws, row, "  source", a.erp_source)
    row = _kv(ws, row, "Marginal tax rate", a.marginal_tax_rate, _PCT)
    if a.effective_tax_rate is not None:
        row = _kv(ws, row, "Effective tax rate", a.effective_tax_rate, _PCT)
    row = _kv(ws, row, "Industry (Damodaran)", a.industry)
    row = _kv(ws, row, "Unlevered beta", a.unlevered_beta, _NUM2)
    row = _kv(ws, row, "  placeholder data?", "YES" if a.unlevered_beta_is_placeholder else "no")
    row = _kv(ws, row, "Debt/Equity (mkt)", a.debt_to_equity, _NUM2)
    coe = a.cost_of_equity
    row = _kv(ws, row, "Beta used", coe.beta_used, _NUM2)
    row = _kv(ws, row, "  source", coe.beta_source or "n/a")
    row = _kv(ws, row, "Regression beta", coe.regression_beta, _NUM2)
    row = _kv(ws, row, "Cost of equity", coe.cost_of_equity, _PCT)
    cod = a.cost_of_debt
    row = _kv(ws, row, "Cost of debt (pre-tax)", cod.pre_tax_cost_of_debt, _PCT)
    row = _kv(ws, row, "Cost of debt (after-tax)", cod.after_tax_cost_of_debt, _PCT)
    row = _kv(ws, row, "  method", cod.method)
    row = _kv(ws, row, "WACC (computed)", a.wacc.wacc, _PCT)
    row = _kv(ws, row, "WACC (used)", a.wacc_used, _PCT)
    if a.used_placeholder_data:
        row += 1
        ws.cell(row=row, column=1, value="⚠ Cost-of-capital inputs use PLACEHOLDER Damodaran data.").font = _BOLD
    _autosize(ws, {1: 26, 2: 28})


def _dcf_sheet(wb: Workbook, r: ValuationReport) -> None:
    ws = wb.create_sheet("DCF")
    _title(ws, "Discounted Cash Flow (FCFF)")
    if r.dcf is None:
        ws.cell(row=3, column=1, value=f"DCF not run / not applicable ({r.dcf_status}).")
        for stub in r.alt_valuations:
            ws.append([])
            ws.append([stub.method, stub.status, stub.reason])
        return
    d = r.dcf
    _header_row(ws, 3, ["Year", "Projected FCFF", "Discount factor", "PV of FCFF"])
    row = 4
    for i, (fcff, df, pv) in enumerate(zip(d.projected_fcff, d.discount_factors, d.pv_fcff), start=1):
        ws.cell(row=row, column=1, value=i)
        ws.cell(row=row, column=2, value=fcff).number_format = _MONEY
        ws.cell(row=row, column=3, value=df).number_format = "0.0000"
        ws.cell(row=row, column=4, value=pv).number_format = _MONEY
        row += 1
    row += 1
    row = _kv(ws, row, "WACC", d.wacc, _PCT)
    row = _kv(ws, row, "Terminal growth", d.terminal_growth, _PCT)
    row = _kv(ws, row, "PV explicit FCFF", d.pv_explicit_fcff, _MONEY)
    row = _kv(ws, row, "Terminal value", d.terminal_value, _MONEY)
    row = _kv(ws, row, "PV terminal value", d.pv_terminal_value, _MONEY)
    row = _kv(ws, row, "TV % of EV", d.terminal_value_pct_of_ev, _PCT)
    row = _kv(ws, row, "Enterprise value", d.enterprise_value, _MONEY)
    row = _kv(ws, row, "Net debt", d.net_debt, _MONEY)
    row = _kv(ws, row, "Equity value", d.equity_value, _MONEY)
    row = _kv(ws, row, "Value per share", d.value_per_share, _NUM2)
    _autosize(ws, {1: 10, 2: 18, 3: 16, 4: 18})


def _comps_sheet(wb: Workbook, r: ValuationReport) -> None:
    ws = wb.create_sheet("Comps")
    _title(ws, "Comparable Company Analysis")
    c = r.comps
    if c is None or not c.peers:
        ws.cell(row=3, column=1, value="No comps available.")
        return
    _header_row(ws, 3, ["Ticker", "Mkt cap", "EV", "P/E", "EV/EBITDA", "EV/Sales", "P/B"])
    row = 4
    for p in [c.target_metrics] + c.peers if c.target_metrics else c.peers:
        is_target = c.target_metrics is not None and p.ticker == c.target_metrics.ticker
        ws.cell(row=row, column=1, value=p.ticker + (" (target)" if is_target else "")).font = _BOLD if is_target else Font()
        ws.cell(row=row, column=2, value=p.market_cap).number_format = _MONEY
        ws.cell(row=row, column=3, value=p.enterprise_value).number_format = _MONEY
        for col, val in zip((4, 5, 6, 7), (p.pe, p.ev_ebitda, p.ev_sales, p.pb)):
            ws.cell(row=row, column=col, value=val).number_format = _NUM2
        row += 1

    row += 1
    ws.cell(row=row, column=1, value="Peer median multiples").font = _BOLD
    row += 1
    _header_row(ws, row, ["Multiple", "n", "Median", "Min", "Max", "Implied $/sh"])
    row += 1
    implied_map = {iv.multiple: iv for iv in c.implied_values}
    for m, stat in c.multiple_stats.items():
        ws.cell(row=row, column=1, value=m)
        ws.cell(row=row, column=2, value=stat.n)
        for col, val in zip((3, 4, 5), (stat.median, stat.minimum, stat.maximum)):
            ws.cell(row=row, column=col, value=val).number_format = _NUM2
        iv = implied_map.get(m)
        if iv and iv.implied_value_per_share:
            ws.cell(row=row, column=6, value=iv.implied_value_per_share).number_format = _NUM2
        row += 1
    row += 1
    if c.comps_value_base:
        _kv(ws, row, "Comps range (low/base/high)",
            f"{c.comps_value_low:,.2f} / {c.comps_value_base:,.2f} / {c.comps_value_high:,.2f}")
    _autosize(ws, {1: 16, 2: 14, 3: 14, 4: 12, 5: 12, 6: 14, 7: 12})


def _sensitivity_sheet(wb: Workbook, r: ValuationReport) -> None:
    ws = wb.create_sheet("Sensitivity")
    _title(ws, "Sensitivity: value/share by WACC (rows) × terminal g (cols)")
    s = r.sensitivity
    if s is None:
        ws.cell(row=3, column=1, value="No sensitivity grid (DCF not run).")
        return
    start_row = 3
    ws.cell(row=start_row, column=1, value="WACC \\ g").font = _BOLD
    for j, g in enumerate(s.growth_axis, start=2):
        c = ws.cell(row=start_row, column=j, value=g)
        c.number_format = _PCT
        c.font = _BOLD
    for i, wacc in enumerate(s.wacc_axis, start=1):
        rr = start_row + i
        wc = ws.cell(row=rr, column=1, value=wacc)
        wc.number_format = _PCT
        wc.font = _BOLD
        for j, val in enumerate(s.matrix[i - 1], start=2):
            cell = ws.cell(row=rr, column=j, value=val)
            cell.number_format = _NUM2
    # Heatmap color scale across the value cells.
    first = f"B{start_row + 1}"
    last = f"{get_column_letter(1 + len(s.growth_axis))}{start_row + len(s.wacc_axis)}"
    ws.conditional_formatting.add(
        f"{first}:{last}",
        ColorScaleRule(start_type="min", start_color="F8696B",
                       mid_type="percentile", mid_value=50, mid_color="FFEB84",
                       end_type="max", end_color="63BE7B"),
    )
    _autosize(ws, {c: 12 for c in range(1, 2 + len(s.growth_axis))})


def _football_sheet(wb: Workbook, r: ValuationReport) -> None:
    ws = wb.create_sheet("Football Field")
    _title(ws, "Football Field — valuation ranges")
    ff = r.football_field
    if ff is None or not ff.bars:
        ws.cell(row=3, column=1, value="No football-field data.")
        return
    if ff.current_price is not None:
        _kv(ws, 3, "Current price", ff.current_price, _NUM2)
    _header_row(ws, 5, ["Method", "Low", "Base", "High"])
    row = 6
    for b in ff.bars:
        ws.cell(row=row, column=1, value=b.label)
        for col, val in zip((2, 3, 4), (b.low, b.base, b.high)):
            ws.cell(row=row, column=col, value=val).number_format = _NUM2
        row += 1
    _autosize(ws, {1: 18, 2: 12, 3: 12, 4: 12})


def _financials_sheet(wb: Workbook, r: ValuationReport) -> None:
    # Historical statements aren't carried on the report object; this sheet is a
    # placeholder noting where they live (the normalized provider output).
    ws = wb.create_sheet("Financials")
    _title(ws, "Historical Financials")
    ws.cell(row=3, column=1,
            value="Normalized statements are available via the provider layer; "
                  "embedding the full history in the report payload is a TODO.")


def build_workbook(report: ValuationReport) -> Workbook:
    """Build the full multi-sheet workbook for a report."""
    wb = Workbook()
    _summary_sheet(wb, report)
    _assumptions_sheet(wb, report)
    _dcf_sheet(wb, report)
    _comps_sheet(wb, report)
    _sensitivity_sheet(wb, report)
    _football_sheet(wb, report)
    _financials_sheet(wb, report)
    return wb


def workbook_bytes(report: ValuationReport) -> bytes:
    """Serialize the workbook to .xlsx bytes (for an HTTP download)."""
    buf = BytesIO()
    build_workbook(report).save(buf)
    return buf.getvalue()
