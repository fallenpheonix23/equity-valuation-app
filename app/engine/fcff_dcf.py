"""Free Cash Flow to the Firm (FCFF) discounted cash flow valuation.

FCFF (per year)::

    FCFF = EBIT * (1 - tax_rate) + D&A - CapEx - ΔNWC

Enterprise value discounts the explicit FCFFs plus the discounted Gordon-Growth
terminal value at WACC (end-of-year convention). Equity value backs out net
debt; per-share divides by shares outstanding::

    EV          = Σ FCFF_t / (1+WACC)^t  +  TV_N / (1+WACC)^N
    Equity      = EV - net_debt
    Per share   = Equity / shares_outstanding

Pure math (``compute_fcff``, ``run_fcff_dcf``) is separated from the data-wiring
helper (``fcff_from_financials``) so the math is unit-testable on hand inputs.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from app.engine.terminal_value import gordon_growth_terminal_value
from app.schema.normalized import AnnualFinancials


def compute_fcff(
    *,
    ebit: float,
    tax_rate: float,
    dep_amort: float,
    capex: float,
    delta_nwc: float,
) -> float:
    """FCFF = EBIT*(1-tax) + D&A - CapEx - ΔNWC.

    ``capex`` is a positive outflow magnitude; ``delta_nwc`` is the increase in
    net working capital (a use of cash when positive).
    """
    nopat = ebit * (1.0 - tax_rate)
    return nopat + dep_amort - capex - delta_nwc


class FCFFComponents(BaseModel):
    """Base-year FCFF plus its components, with any missing inputs flagged."""

    fcff: Optional[float] = None
    ebit: Optional[float] = None
    tax_rate: Optional[float] = None
    dep_amort: Optional[float] = None
    capex: Optional[float] = None
    delta_nwc: Optional[float] = None
    missing: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def _net_working_capital(period: AnnualFinancials) -> Optional[float]:
    """Operating NWC = (current assets - cash - ST investments) - (current liabilities - ST debt).

    Excludes cash/marketable securities (non-operating) and short-term debt
    (financing). Returns None if the core current-asset/liability lines are
    missing.
    """
    bs = period.balance_sheet
    if bs.total_current_assets is None or bs.total_current_liabilities is None:
        return None
    cash = bs.cash_and_equivalents or 0.0
    sti = bs.short_term_investments or 0.0
    std = bs.short_term_debt or 0.0
    operating_ca = bs.total_current_assets - cash - sti
    operating_cl = bs.total_current_liabilities - std
    return operating_ca - operating_cl


def fcff_from_financials(
    latest: AnnualFinancials,
    prior: Optional[AnnualFinancials],
    *,
    tax_rate: float,
) -> FCFFComponents:
    """Build base-year FCFF from normalized statements (ΔNWC needs the prior year).

    Never fabricates: each unavailable driver is recorded in ``missing`` and
    FCFF is left ``None`` if a required input is absent.
    """
    comp = FCFFComponents(tax_rate=tax_rate)
    inc, cf = latest.income_statement, latest.cash_flow

    comp.ebit = inc.operating_income
    if comp.ebit is None:
        comp.missing.append("income_statement.operating_income")

    # Prefer cash-flow D&A; fall back to income-statement D&A.
    comp.dep_amort = cf.depreciation_amortization
    if comp.dep_amort is None:
        comp.dep_amort = inc.depreciation_amortization
    if comp.dep_amort is None:
        comp.missing.append("cash_flow.depreciation_amortization")

    comp.capex = cf.capital_expenditures
    if comp.capex is None:
        comp.missing.append("cash_flow.capital_expenditures")

    # ΔNWC requires both years.
    nwc_now = _net_working_capital(latest)
    nwc_prior = _net_working_capital(prior) if prior is not None else None
    if nwc_now is not None and nwc_prior is not None:
        comp.delta_nwc = nwc_now - nwc_prior
    else:
        comp.delta_nwc = None
        comp.missing.append("delta_nwc(requires two years of working-capital lines)")

    if comp.ebit is not None and comp.dep_amort is not None and comp.capex is not None and comp.delta_nwc is not None:
        comp.fcff = compute_fcff(
            ebit=comp.ebit,
            tax_rate=tax_rate,
            dep_amort=comp.dep_amort,
            capex=comp.capex,
            delta_nwc=comp.delta_nwc,
        )
    else:
        comp.notes.append("FCFF not computable: missing one or more drivers (see 'missing').")
    return comp


class DCFResult(BaseModel):
    enterprise_value: float
    equity_value: Optional[float] = None
    value_per_share: Optional[float] = None

    pv_explicit_fcff: float
    pv_terminal_value: float
    terminal_value: float = Field(..., description="Undiscounted terminal value at year N.")
    terminal_value_pct_of_ev: float = Field(..., description="PV(TV) / EV — sanity flag.")

    wacc: float
    terminal_growth: float
    years: int
    net_debt: Optional[float] = None
    shares_outstanding: Optional[float] = None

    projected_fcff: list[float]
    discount_factors: list[float]
    pv_fcff: list[float]
    notes: list[str] = Field(default_factory=list)


def run_fcff_dcf(
    projected_fcff: list[float],
    *,
    wacc: float,
    terminal_growth: float,
    net_debt: Optional[float] = None,
    shares_outstanding: Optional[float] = None,
) -> DCFResult:
    """Discount explicit FCFFs + Gordon terminal value to EV / equity / per-share.

    Raises:
        ValueError: if ``projected_fcff`` is empty or ``wacc <= 0``.
        TerminalGrowthError: via terminal value if ``terminal_growth >= wacc``.
    """
    if not projected_fcff:
        raise ValueError("projected_fcff must be non-empty.")
    if wacc <= 0:
        raise ValueError(f"WACC must be positive, got {wacc}.")

    n = len(projected_fcff)
    discount_factors = [1.0 / (1.0 + wacc) ** t for t in range(1, n + 1)]
    pv_fcff = [fcff * df for fcff, df in zip(projected_fcff, discount_factors)]
    pv_explicit = sum(pv_fcff)

    tv = gordon_growth_terminal_value(projected_fcff[-1], wacc, terminal_growth)
    pv_tv = tv.terminal_value * discount_factors[-1]

    ev = pv_explicit + pv_tv
    equity_value = ev - net_debt if net_debt is not None else None
    per_share = (
        equity_value / shares_outstanding
        if equity_value is not None and shares_outstanding
        else None
    )

    notes: list[str] = []
    tv_pct = pv_tv / ev if ev else 0.0
    if tv_pct > 0.80:
        notes.append(
            f"Terminal value is {tv_pct:.0%} of EV — valuation is highly "
            "sensitive to terminal assumptions."
        )

    return DCFResult(
        enterprise_value=ev,
        equity_value=equity_value,
        value_per_share=per_share,
        pv_explicit_fcff=pv_explicit,
        pv_terminal_value=pv_tv,
        terminal_value=tv.terminal_value,
        terminal_value_pct_of_ev=tv_pct,
        wacc=wacc,
        terminal_growth=terminal_growth,
        years=n,
        net_debt=net_debt,
        shares_outstanding=shares_outstanding,
        projected_fcff=projected_fcff,
        discount_factors=discount_factors,
        pv_fcff=pv_fcff,
        notes=notes,
    )
