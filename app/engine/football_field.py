"""Football-field payload: low/base/high valuation ranges by method.

One bar per valuation approach so the frontend can draw the classic
football-field chart against the current price:

* **DCF** — base value with a low/high band (from the sensitivity grid).
* **Each comp multiple** — target metric valued at the peer **min / median /
  max** of that multiple (the standard comps range).
* **52-week trading range** — low / current price / high.

Bars are only emitted when their inputs exist; nothing is fabricated.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from app.engine.comps import ComparablesResult, imply_from_multiple

_MULTIPLE_LABELS = {
    "pe": "P/E",
    "ev_ebitda": "EV/EBITDA",
    "ev_sales": "EV/Sales",
    "pb": "P/B",
}


class FootballFieldBar(BaseModel):
    label: str
    method: str
    low: float
    base: float
    high: float
    note: Optional[str] = None


class FootballFieldResult(BaseModel):
    current_price: Optional[float] = None
    bars: list[FootballFieldBar] = Field(default_factory=list)
    overall_low: Optional[float] = None
    overall_high: Optional[float] = None
    notes: list[str] = Field(default_factory=list)


def _ordered(values: list[float], base: float) -> tuple[float, float, float]:
    """Return (low, base, high) with base clamped into [low, high]."""
    low, high = min(values), max(values)
    return low, min(max(base, low), high), high


def build_football_field(
    *,
    comps: Optional[ComparablesResult],
    shares_outstanding: Optional[float],
    current_price: Optional[float] = None,
    dcf_value: Optional[float] = None,
    dcf_low: Optional[float] = None,
    dcf_high: Optional[float] = None,
    fifty_two_week_low: Optional[float] = None,
    fifty_two_week_high: Optional[float] = None,
) -> FootballFieldResult:
    """Assemble football-field bars from DCF, comps, and the 52-week range."""
    result = FootballFieldResult(current_price=current_price)

    # DCF bar (band from sensitivity, falling back to a flat bar).
    if dcf_value is not None and dcf_value > 0:
        low = dcf_low if (dcf_low is not None and dcf_low > 0) else dcf_value
        high = dcf_high if (dcf_high is not None and dcf_high > 0) else dcf_value
        lo, base, hi = _ordered([low, high, dcf_value], dcf_value)
        result.bars.append(FootballFieldBar(
            label="DCF (FCFF)", method="dcf", low=lo, base=base, high=hi,
            note=None if (dcf_low is not None) else "Flat bar (no sensitivity band).",
        ))

    # One bar per comp multiple: target valued at peer min/median/max.
    if comps is not None and comps.target_metrics is not None:
        target = comps.target_metrics
        for mult, stat in comps.multiple_stats.items():
            if stat.n == 0:
                continue
            triplet = []
            for use in ("minimum", "median", "maximum"):
                iv = imply_from_multiple(target, stat, shares_outstanding=shares_outstanding, use=use)
                triplet.append(iv.implied_value_per_share if iv else None)
            lo_v, base_v, hi_v = triplet
            if None in triplet or any(v is not None and v <= 0 for v in triplet):
                continue
            lo, base, hi = _ordered([lo_v, hi_v], base_v)
            result.bars.append(FootballFieldBar(
                label=_MULTIPLE_LABELS.get(mult, mult), method=f"comps:{mult}",
                low=lo, base=base, high=hi,
            ))

    # 52-week trading range.
    if fifty_two_week_low is not None and fifty_two_week_high is not None:
        base = current_price if current_price is not None else (fifty_two_week_low + fifty_two_week_high) / 2.0
        lo, base, hi = _ordered([fifty_two_week_low, fifty_two_week_high], base)
        result.bars.append(FootballFieldBar(
            label="52-week range", method="trading_range", low=lo, base=base, high=hi,
        ))

    if result.bars:
        result.overall_low = min(b.low for b in result.bars)
        result.overall_high = max(b.high for b in result.bars)
    else:
        result.notes.append("No valuation bars available.")
    return result
