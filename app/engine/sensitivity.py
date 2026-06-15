"""2D sensitivity grid: DCF value per share over WACC x terminal growth.

Re-runs the FCFF DCF (same projected FCFFs, net debt, shares) across a grid of
WACC and terminal-growth values centered on the base case. The result is a
matrix the frontend can heatmap. Cells where ``g >= WACC`` (Gordon Growth
undefined) or ``WACC <= 0`` are ``None`` rather than fabricated.

Axes are centered on the base: e.g. base WACC 9% with delta 2% and 5 steps ->
[7%, 8%, 9%, 10%, 11%].
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from app.engine.fcff_dcf import run_fcff_dcf
from app.engine.terminal_value import TerminalGrowthError


def centered_axis(base: float, delta: float, steps: int) -> list[float]:
    """Return ``steps`` values symmetric around ``base`` spanning ``base ± delta``."""
    if steps <= 1:
        return [round(base, 10)]
    incr = (2.0 * delta) / (steps - 1)
    return [round(base - delta + i * incr, 10) for i in range(steps)]


class SensitivityResult(BaseModel):
    metric: str = "value_per_share"
    wacc_axis: list[float] = Field(..., description="Row axis: WACC values.")
    growth_axis: list[float] = Field(..., description="Column axis: terminal growth values.")
    matrix: list[list[Optional[float]]] = Field(
        ..., description="matrix[i][j] = value at wacc_axis[i], growth_axis[j]; None if invalid."
    )
    base_wacc: float
    base_terminal_growth: float
    base_value: Optional[float] = None
    notes: list[str] = Field(default_factory=list)


def generate_sensitivity(
    projected_fcff: list[float],
    *,
    base_wacc: float,
    base_terminal_growth: float,
    net_debt: Optional[float],
    shares_outstanding: Optional[float],
    wacc_delta: float = 0.02,
    wacc_steps: int = 5,
    growth_delta: float = 0.01,
    growth_steps: int = 5,
) -> SensitivityResult:
    """Build the WACC x terminal-growth value-per-share grid."""
    wacc_axis = centered_axis(base_wacc, wacc_delta, wacc_steps)
    growth_axis = centered_axis(base_terminal_growth, growth_delta, growth_steps)

    matrix: list[list[Optional[float]]] = []
    invalid = 0
    for wacc in wacc_axis:
        row: list[Optional[float]] = []
        for g in growth_axis:
            if wacc <= 0 or g >= wacc:
                row.append(None)
                invalid += 1
                continue
            try:
                res = run_fcff_dcf(
                    projected_fcff, wacc=wacc, terminal_growth=g,
                    net_debt=net_debt, shares_outstanding=shares_outstanding,
                )
                value = res.value_per_share if res.value_per_share is not None else res.equity_value
                row.append(value)
            except (TerminalGrowthError, ValueError):
                row.append(None)
                invalid += 1
        matrix.append(row)

    notes: list[str] = []
    if invalid:
        notes.append(f"{invalid} cell(s) invalid (g >= WACC) — shown as null.")
    if shares_outstanding is None:
        notes.append("Shares outstanding unavailable; matrix is equity value, not per share.")

    base_value = None
    try:
        base_res = run_fcff_dcf(
            projected_fcff, wacc=base_wacc, terminal_growth=base_terminal_growth,
            net_debt=net_debt, shares_outstanding=shares_outstanding,
        )
        base_value = base_res.value_per_share if base_res.value_per_share is not None else base_res.equity_value
    except (TerminalGrowthError, ValueError):
        pass

    return SensitivityResult(
        metric="value_per_share" if shares_outstanding else "equity_value",
        wacc_axis=wacc_axis, growth_axis=growth_axis, matrix=matrix,
        base_wacc=base_wacc, base_terminal_growth=base_terminal_growth,
        base_value=base_value, notes=notes,
    )
