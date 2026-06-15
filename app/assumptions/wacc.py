"""Weighted Average Cost of Capital (WACC) and its components.

WACC = (E/V) * cost_of_equity + (D/V) * after-tax cost_of_debt

* Equity value E = market capitalization (market-value weight).
* Debt value D = book total debt as a proxy for market value (flagged).
* Cost of debt: ``interest_expense / total_debt`` when available; otherwise a
  synthetic-rating spread from interest coverage; otherwise a default
  investment-grade spread. The method used is always recorded.

The risk-free rate is fetched from the 10Y Treasury (``^TNX``) via yfinance; a
FRED adapter is stubbed for later. Pure WACC math takes ``rf`` as an input so it
stays unit-testable.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

# Synthetic rating spreads over the risk-free rate, keyed by interest-coverage
# ratio (EBIT / interest expense). Approximate Damodaran "large cap" table.
# (min_coverage, spread_decimal) sorted descending by coverage.
_COVERAGE_SPREADS: list[tuple[float, float]] = [
    (8.50, 0.0069),   # AAA/AA
    (6.50, 0.0085),   # AA/A
    (5.50, 0.0107),   # A
    (4.25, 0.0118),   # A-
    (3.00, 0.0133),   # BBB
    (2.50, 0.0200),   # BB+
    (2.25, 0.0240),   # BB
    (2.00, 0.0351),   # B+
    (1.75, 0.0421),   # B
    (1.50, 0.0515),   # B-
    (1.25, 0.0820),   # CCC
    (0.80, 0.0864),   # CC
    (0.50, 0.1134),   # C
    (float("-inf"), 0.1512),  # D
]
DEFAULT_SPREAD = 0.0118  # fallback ~A- when nothing better is available


def synthetic_spread_from_coverage(interest_coverage: float) -> float:
    """Map an interest-coverage ratio to a default-spread (Damodaran-style)."""
    for min_cov, spread in _COVERAGE_SPREADS:
        if interest_coverage >= min_cov:
            return spread
    return _COVERAGE_SPREADS[-1][1]


class CostOfDebtResult(BaseModel):
    pre_tax_cost_of_debt: Optional[float] = None
    after_tax_cost_of_debt: Optional[float] = None
    tax_rate: float
    method: str = Field(..., description="How the cost of debt was derived.")
    note: Optional[str] = None


def build_cost_of_debt(
    *,
    interest_expense: Optional[float],
    total_debt: Optional[float],
    ebit: Optional[float],
    tax_rate: float,
    risk_free_rate: float,
    default_spread: float = DEFAULT_SPREAD,
) -> CostOfDebtResult:
    """Estimate pre- and after-tax cost of debt, recording the method used.

    Priority:
    1. **effective**: interest_expense / total_debt (when both present, debt>0).
    2. **synthetic_rating**: rf + spread(EBIT / interest_expense coverage).
    3. **default_spread**: rf + a default investment-grade spread.
    """
    pre_tax: Optional[float] = None
    method: str
    note: Optional[str] = None

    if interest_expense is not None and total_debt and total_debt > 0:
        pre_tax = interest_expense / total_debt
        method = "effective(interest_expense/total_debt)"
    elif interest_expense is not None and interest_expense > 0 and ebit is not None:
        coverage = ebit / interest_expense
        pre_tax = risk_free_rate + synthetic_spread_from_coverage(coverage)
        method = "synthetic_rating(interest_coverage)"
        note = f"Interest coverage = {coverage:.2f}."
    else:
        pre_tax = risk_free_rate + default_spread
        method = "default_spread_proxy"
        note = "No interest expense reported; used default investment-grade spread."

    after_tax = pre_tax * (1.0 - tax_rate) if pre_tax is not None else None
    return CostOfDebtResult(
        pre_tax_cost_of_debt=pre_tax,
        after_tax_cost_of_debt=after_tax,
        tax_rate=tax_rate,
        method=method,
        note=note,
    )


class WACCResult(BaseModel):
    wacc: Optional[float] = None
    cost_of_equity: float
    after_tax_cost_of_debt: float
    weight_equity: float
    weight_debt: float
    equity_value: float = Field(..., description="Market cap used as equity weight.")
    debt_value: float = Field(..., description="Total debt (book, MV proxy) as debt weight.")
    debt_value_is_book_proxy: bool = True
    notes: list[str] = Field(default_factory=list)


def compute_wacc(
    *,
    cost_of_equity: float,
    after_tax_cost_of_debt: float,
    equity_value: float,
    debt_value: float,
) -> WACCResult:
    """Market-value-weighted WACC. Debt value defaults to book (flagged)."""
    notes: list[str] = []
    total = equity_value + debt_value
    if total <= 0:
        return WACCResult(
            wacc=None,
            cost_of_equity=cost_of_equity,
            after_tax_cost_of_debt=after_tax_cost_of_debt,
            weight_equity=0.0,
            weight_debt=0.0,
            equity_value=equity_value,
            debt_value=debt_value,
            notes=["Total capital is zero/negative; WACC not computable."],
        )
    w_e = equity_value / total
    w_d = debt_value / total
    wacc = w_e * cost_of_equity + w_d * after_tax_cost_of_debt
    notes.append("Debt valued at book as a proxy for market value.")
    return WACCResult(
        wacc=wacc,
        cost_of_equity=cost_of_equity,
        after_tax_cost_of_debt=after_tax_cost_of_debt,
        weight_equity=w_e,
        weight_debt=w_d,
        equity_value=equity_value,
        debt_value=debt_value,
        notes=notes,
    )


# ---------------------------------------------------------------------------
# Risk-free rate sources
# ---------------------------------------------------------------------------

def get_risk_free_rate_tnx() -> Optional[float]:
    """10Y Treasury yield (decimal) from yfinance ``^TNX``.

    ``^TNX`` quotes the yield in percent (e.g. 4.25 => 4.25%). Returns ``None``
    on any failure so callers can fall back without crashing.
    """
    try:
        import yfinance as yf

        hist = yf.Ticker("^TNX").history(period="5d", interval="1d")
        if hist is None or hist.empty or "Close" not in hist:
            return None
        return float(hist["Close"].dropna().iloc[-1]) / 100.0
    except Exception:
        return None


class FredRiskFreeAdapter:
    """Stub for a future FRED-based risk-free source (e.g. series DGS10).

    TODO: implement using the FRED API (free key) for a more authoritative rate;
    keep the same ``get_rate()`` contract so it can swap in for ^TNX.
    """

    def get_rate(self) -> Optional[float]:  # pragma: no cover - stub
        raise NotImplementedError("FRED adapter not yet implemented (TODO).")
