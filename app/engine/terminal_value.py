"""Terminal value via the Gordon Growth (perpetuity) model.

    TV_N = FCFF_{N+1} / (WACC - g) = FCFF_N * (1 + g) / (WACC - g)

``TV_N`` is the value as of the end of the explicit forecast (year N); the DCF
discounts it back to present. A perpetuity growth rate ``g >= WACC`` is
economically nonsensical (infinite value) and is rejected with a clear error.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class TerminalGrowthError(ValueError):
    """Raised when terminal growth >= WACC (Gordon Growth is undefined)."""


class TerminalValueResult(BaseModel):
    terminal_value: float = Field(..., description="Undiscounted value as of end of year N.")
    method: str = "gordon_growth"
    wacc: float
    terminal_growth: float
    fcff_last_year: float = Field(..., description="FCFF of the final explicit year (FCFF_N).")
    fcff_terminal: float = Field(..., description="First perpetuity cash flow, FCFF_{N+1}.")


def gordon_growth_terminal_value(
    fcff_last_year: float, wacc: float, terminal_growth: float
) -> TerminalValueResult:
    """Compute the Gordon Growth terminal value at the end of the forecast.

    Raises:
        TerminalGrowthError: if ``terminal_growth >= wacc``.
    """
    if terminal_growth >= wacc:
        raise TerminalGrowthError(
            f"Terminal growth ({terminal_growth:.4f}) must be < WACC ({wacc:.4f}); "
            "Gordon Growth model diverges otherwise."
        )
    fcff_terminal = fcff_last_year * (1.0 + terminal_growth)
    tv = fcff_terminal / (wacc - terminal_growth)
    return TerminalValueResult(
        terminal_value=tv,
        wacc=wacc,
        terminal_growth=terminal_growth,
        fcff_last_year=fcff_last_year,
        fcff_terminal=fcff_terminal,
    )
