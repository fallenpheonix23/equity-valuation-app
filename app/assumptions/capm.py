"""Cost of equity via CAPM.

``cost_of_equity = risk_free_rate + beta * equity_risk_premium``

Per the design brief the **default** beta is a bottom-up industry unlevered beta
(Damodaran) relevered to the company's market-value D/E; the regression beta
(from price history) is reported alongside for comparison, not used by default.

Relevering (Hamada, no debt beta)::

    beta_levered = beta_unlevered * (1 + (1 - tax) * D/E)

All functions are pure and unit-testable.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


def relever_beta(unlevered_beta: float, debt_to_equity: float, tax_rate: float) -> float:
    """Relever an unlevered (asset) beta to a target D/E (Hamada formula)."""
    return unlevered_beta * (1.0 + (1.0 - tax_rate) * debt_to_equity)


def capm_cost_of_equity(risk_free_rate: float, beta: float, equity_risk_premium: float) -> float:
    """CAPM cost of equity: rf + beta * ERP."""
    return risk_free_rate + beta * equity_risk_premium


class CostOfEquityResult(BaseModel):
    """Cost of equity with both beta approaches recorded for transparency."""

    cost_of_equity: Optional[float] = Field(None, description="Selected cost of equity (decimal).")
    beta_used: Optional[float] = Field(None, description="Beta feeding the selected cost of equity.")
    beta_source: Optional[str] = Field(None, description="'bottom_up_relevered' or 'regression'.")

    risk_free_rate: float
    equity_risk_premium: float
    marginal_tax_rate: float
    debt_to_equity: float

    unlevered_beta: Optional[float] = Field(None, description="Industry asset beta (Damodaran).")
    levered_beta_bottom_up: Optional[float] = Field(None, description="Relevered bottom-up beta.")
    regression_beta: Optional[float] = Field(None, description="Beta from price regression.")

    cost_of_equity_bottom_up: Optional[float] = None
    cost_of_equity_regression: Optional[float] = None

    notes: list[str] = Field(default_factory=list)


def build_cost_of_equity(
    *,
    risk_free_rate: float,
    equity_risk_premium: float,
    marginal_tax_rate: float,
    debt_to_equity: float,
    unlevered_beta: Optional[float],
    regression_beta: Optional[float],
    prefer: str = "bottom_up",
) -> CostOfEquityResult:
    """Compute cost of equity both ways and select per ``prefer``.

    Falls back to the regression beta when no bottom-up (industry) beta is
    available, and vice-versa, recording the choice in ``notes``.
    """
    result = CostOfEquityResult(
        risk_free_rate=risk_free_rate,
        equity_risk_premium=equity_risk_premium,
        marginal_tax_rate=marginal_tax_rate,
        debt_to_equity=debt_to_equity,
        unlevered_beta=unlevered_beta,
        regression_beta=regression_beta,
    )

    if unlevered_beta is not None:
        levered = relever_beta(unlevered_beta, debt_to_equity, marginal_tax_rate)
        result.levered_beta_bottom_up = levered
        result.cost_of_equity_bottom_up = capm_cost_of_equity(
            risk_free_rate, levered, equity_risk_premium
        )
    if regression_beta is not None:
        result.cost_of_equity_regression = capm_cost_of_equity(
            risk_free_rate, regression_beta, equity_risk_premium
        )

    # Selection: honor `prefer` when available, else fall back to the other.
    chosen = prefer
    if prefer == "bottom_up" and result.cost_of_equity_bottom_up is None:
        chosen = "regression"
        result.notes.append("No bottom-up beta; fell back to regression beta.")
    elif prefer == "regression" and result.cost_of_equity_regression is None:
        chosen = "bottom_up"
        result.notes.append("No regression beta; fell back to bottom-up beta.")

    if chosen == "bottom_up" and result.cost_of_equity_bottom_up is not None:
        result.cost_of_equity = result.cost_of_equity_bottom_up
        result.beta_used = result.levered_beta_bottom_up
        result.beta_source = "bottom_up_relevered"
    elif chosen == "regression" and result.cost_of_equity_regression is not None:
        result.cost_of_equity = result.cost_of_equity_regression
        result.beta_used = result.regression_beta
        result.beta_source = "regression"
    else:
        result.notes.append("No beta available; cost of equity not estimable.")

    return result
