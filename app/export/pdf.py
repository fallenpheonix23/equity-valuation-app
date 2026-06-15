"""PDF export: a one-page investment-memo from a :class:`ValuationReport`.

Built with reportlab. Layout: title, a confidence-gated recommendation banner, a
key-facts table, a football-field bar chart, and disclaimers (including any
placeholder-data and low-confidence flags). Designed to fit one US-letter page.
"""

from __future__ import annotations

from io import BytesIO
from typing import Optional

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.schema.report import ValuationReport

_NAVY = colors.HexColor("#1F3864")
_CURRENCY_SYMBOL = {"USD": "$", "INR": "₹", "GBP": "£", "EUR": "€"}
# Set per-report by build_memo_pdf so money formats use the right symbol.
_SYM = "$"


def _cur_symbol(code: Optional[str]) -> str:
    if not code:
        return "$"
    return _CURRENCY_SYMBOL.get(code.upper(), code.upper() + " ")


def _fmt_money(v: Optional[float]) -> str:
    return f"{_SYM}{v:,.2f}" if isinstance(v, (int, float)) else "n/a"


def _fmt_pct(v: Optional[float]) -> str:
    return f"{v:.2%}" if isinstance(v, (int, float)) else "n/a"


def _recommendation_text(r: ValuationReport) -> tuple[str, colors.Color]:
    pt = r.price_target
    if pt is None:
        return "No price target available.", colors.grey
    if pt.suppressed:
        band = (pt.direction or "indeterminate").replace("_", " ")
        return (
            f"DIRECTIONAL ONLY — {band.upper()} "
            f"(confidence {r.confidence.score if r.confidence else 'n/a'}/100 below threshold; "
            "precise target suppressed).",
            colors.HexColor("#9C6500"),
        )
    direction = (pt.direction or "").replace("_", " ").upper()
    upside = f" ({pt.upside_pct:+.1%} vs price)" if pt.upside_pct is not None else ""
    color = {
        "undervalued": colors.HexColor("#2E7D32"),
        "overvalued": colors.HexColor("#B00020"),
    }.get(pt.direction or "", _NAVY)
    return f"Target {_fmt_money(pt.value_per_share)}{upside} — {direction}", color


def _football_drawing(r: ValuationReport, width: float = 6.6 * inch) -> Optional[Drawing]:
    ff = r.football_field
    if ff is None or not ff.bars or ff.overall_low is None or ff.overall_high is None:
        return None
    lo, hi = ff.overall_low, ff.overall_high
    if hi <= lo:
        hi = lo + 1.0

    label_w = 1.3 * inch
    plot_w = width - label_w
    bar_h = 12
    gap = 8
    n = len(ff.bars)
    height = n * (bar_h + gap) + 30

    d = Drawing(width, height)

    def x_of(value: float) -> float:
        return label_w + (value - lo) / (hi - lo) * plot_w

    # Bars (top-down).
    for i, b in enumerate(ff.bars):
        y = height - 20 - i * (bar_h + gap)
        d.add(String(2, y + 2, b.label[:18], fontSize=7, fillColor=colors.black))
        x0, x1 = x_of(b.low), x_of(b.high)
        d.add(Rect(x0, y, max(1.0, x1 - x0), bar_h,
                   fillColor=colors.HexColor("#9DC3E6"), strokeColor=_NAVY, strokeWidth=0.5))
        xb = x_of(b.base)
        d.add(Line(xb, y - 1, xb, y + bar_h + 1, strokeColor=_NAVY, strokeWidth=1.2))

    # Current-price reference line.
    if ff.current_price is not None and lo <= ff.current_price <= hi:
        xp = x_of(ff.current_price)
        d.add(Line(xp, 6, xp, height - 6, strokeColor=colors.red, strokeWidth=1, strokeDashArray=[3, 2]))
        d.add(String(xp + 2, 0, f"price {_fmt_money(ff.current_price)}", fontSize=6, fillColor=colors.red))

    # Axis end labels.
    d.add(String(label_w, height - 12, _fmt_money(lo), fontSize=6, fillColor=colors.grey))
    d.add(String(width - 36, height - 12, _fmt_money(hi), fontSize=6, fillColor=colors.grey))
    return d


def build_memo_pdf(report: ValuationReport) -> bytes:
    """Render the one-page memo and return the PDF bytes."""
    global _SYM
    _SYM = _cur_symbol(report.currency)
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=letter,
        leftMargin=0.6 * inch, rightMargin=0.6 * inch,
        topMargin=0.5 * inch, bottomMargin=0.5 * inch,
        title=f"{report.ticker} Investment Memo",
    )
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Title"], fontSize=16, textColor=_NAVY, spaceAfter=2)
    sub = ParagraphStyle("sub", parent=styles["Normal"], fontSize=9, textColor=colors.grey)
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=7.5, textColor=colors.grey, leading=9)
    flow = []

    flow.append(Paragraph(f"{report.company_name or report.ticker} ({report.ticker})", h1))
    sector = report.sector_classification.sector_group.value if report.sector_classification else "n/a"
    flow.append(Paragraph(
        f"Investment Memo · {report.as_of.strftime('%Y-%m-%d')} · sector: {sector} · "
        f"DCF status: {report.dcf_status}", sub))
    flow.append(Spacer(1, 8))

    # Recommendation banner.
    rec_text, rec_color = _recommendation_text(report)
    banner = Table([[Paragraph(f"<b>{rec_text}</b>",
                               ParagraphStyle("rec", parent=styles["Normal"], fontSize=11,
                                              textColor=colors.white))]],
                   colWidths=[7.3 * inch])
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), rec_color),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    flow.append(banner)
    flow.append(Spacer(1, 10))

    # Key facts (two columns of label/value).
    m = report.market
    a = report.assumptions
    conf = report.confidence
    facts = [
        ["Current price", _fmt_money(m.price) if m else "n/a",
         "WACC (used)", _fmt_pct(a.wacc_used) if a else "n/a"],
        ["Market cap", f"{_SYM}{m.market_cap:,.0f}" if (m and m.market_cap) else "n/a",
         "Cost of equity", _fmt_pct(a.cost_of_equity.cost_of_equity) if a else "n/a"],
        ["DCF value/share", _fmt_money(report.dcf.value_per_share) if report.dcf else "n/a",
         "Cost of debt (a/t)", _fmt_pct(a.cost_of_debt.after_tax_cost_of_debt) if a else "n/a"],
        ["Comps base/share", _fmt_money(report.comps.comps_value_base) if report.comps else "n/a",
         "Beta used", f"{a.cost_of_equity.beta_used:.2f}" if (a and a.cost_of_equity.beta_used) else "n/a"],
        ["Confidence", f"{conf.score}/100" if conf else "n/a",
         "Terminal g", _fmt_pct(report.dcf.terminal_growth) if report.dcf else "n/a"],
    ]
    table = Table(facts, colWidths=[1.5 * inch, 1.9 * inch, 1.6 * inch, 1.7 * inch])
    table.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TEXTCOLOR", (0, 0), (0, -1), _NAVY), ("TEXTCOLOR", (2, 0), (2, -1), _NAVY),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"), ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#F2F5FB")]),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    flow.append(table)
    flow.append(Spacer(1, 12))

    # Football field chart.
    flow.append(Paragraph("<b>Football Field — valuation ranges</b>",
                          ParagraphStyle("ffh", parent=styles["Normal"], fontSize=10, textColor=_NAVY)))
    drawing = _football_drawing(report)
    if drawing is not None:
        flow.append(drawing)
    else:
        flow.append(Paragraph("No football-field data available.", small))
    flow.append(Spacer(1, 10))

    # Disclaimers / flags.
    notes = ["Generated by the equity-valuation API (v1, US-listed). For research use only; not investment advice."]
    if a and a.used_placeholder_data:
        notes.append("⚠ Cost-of-capital inputs use PLACEHOLDER Damodaran data — replace with real datasets.")
    if conf and conf.directional_only:
        notes.append("⚠ Confidence below threshold: treat as directional only.")
    if report.warnings:
        notes.append("Warnings: " + "; ".join(report.warnings[:4]))
    flow.append(Paragraph("<br/>".join(notes), small))

    doc.build(flow)
    return buf.getvalue()
