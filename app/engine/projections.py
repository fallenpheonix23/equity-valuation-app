"""Simple FCFF projection for the explicit forecast period.

v1 uses a transparent constant- or fading-growth path applied to a base-year
FCFF. This is deliberately lean; a richer driver-based model (revenue growth ->
margins -> reinvestment) can replace :func:`project_fcff` later without touching
the DCF math, which consumes only the resulting list of FCFFs.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ProjectionResult(BaseModel):
    base_fcff: float = Field(..., description="Most recent actual / starting FCFF.")
    years: int
    growth_rates: list[float] = Field(..., description="Per-year growth rate applied (decimals).")
    projected_fcff: list[float] = Field(..., description="Projected FCFF for years 1..N.")
    terminal_growth: float
    method: str
    notes: list[str] = Field(default_factory=list)


def fade_growth_path(initial_growth: float, terminal_growth: float, years: int) -> list[float]:
    """Linearly fade the growth rate from ``initial_growth`` to ``terminal_growth``.

    Year 1 uses ``initial_growth``; year N uses ``terminal_growth``. With a
    single year the path is just ``[terminal_growth]``.
    """
    if years <= 0:
        return []
    if years == 1:
        return [terminal_growth]
    step = (terminal_growth - initial_growth) / (years - 1)
    return [initial_growth + step * i for i in range(years)]


def project_fcff(
    base_fcff: float,
    *,
    years: int = 5,
    initial_growth: float = 0.08,
    terminal_growth: float = 0.025,
) -> ProjectionResult:
    """Project FCFF forward by compounding a fading growth path off the base.

    ``projected_fcff[t] = projected_fcff[t-1] * (1 + growth_rates[t])`` with the
    growth path fading from ``initial_growth`` to ``terminal_growth``.
    """
    growth_rates = fade_growth_path(initial_growth, terminal_growth, years)
    projected: list[float] = []
    prev = base_fcff
    for g in growth_rates:
        prev = prev * (1.0 + g)
        projected.append(prev)
    return ProjectionResult(
        base_fcff=base_fcff,
        years=years,
        growth_rates=growth_rates,
        projected_fcff=projected,
        terminal_growth=terminal_growth,
        method="fading_growth",
        notes=[
            f"FCFF grown from base at {initial_growth:.1%} fading linearly to "
            f"{terminal_growth:.1%} over {years}y (v1 placeholder for a driver-based model)."
        ],
    )
