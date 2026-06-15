"""Stubs for non-FCFF valuation paths (DDM, P/B-vs-ROE, NAV/P-FFO).

Per design principle 2-3, financials/REITs do NOT get a standard FCFF DCF. The
orchestrator routes them here. These are **honest stubs**: they return a clearly
flagged ``NOT_IMPLEMENTED`` payload (never a fabricated number) so the report
can show "alternative model pending" rather than a fake DCF.

TODO (future build step):
* DDM: project dividends, discount at cost of equity (rf + beta*ERP).
* Excess-return / P-B-vs-ROE: justified P/B = (ROE - g) / (cost_of_equity - g).
* REIT: NAV and P/FFO multiples.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class AltValuationStub(BaseModel):
    method: str
    status: str = "NOT_IMPLEMENTED"
    reason: str
    todo: str
    inputs_echo: dict[str, Any] = Field(default_factory=dict)
    value_per_share: Optional[float] = None  # always None until implemented


def ddm_stub(**inputs: Any) -> AltValuationStub:
    """Dividend Discount Model placeholder (for banks/insurers)."""
    return AltValuationStub(
        method="DDM",
        reason="FCFF DCF not applicable for this sector; DDM not yet implemented.",
        todo="Project dividends and discount at CAPM cost of equity.",
        inputs_echo=inputs,
    )


def pb_roe_stub(**inputs: Any) -> AltValuationStub:
    """P/B-vs-ROE (excess return) placeholder (for banks/insurers)."""
    return AltValuationStub(
        method="P/B-vs-ROE",
        reason="FCFF DCF not applicable for this sector; excess-return model not yet implemented.",
        todo="Justified P/B = (ROE - g) / (cost_of_equity - g); apply to book value.",
        inputs_echo=inputs,
    )


def reit_nav_stub(**inputs: Any) -> AltValuationStub:
    """NAV / P-FFO placeholder (for REITs)."""
    return AltValuationStub(
        method="NAV / P-FFO",
        reason="FCFF DCF not applicable for REITs; NAV/P-FFO not yet implemented.",
        todo="Estimate NAV from cap-rate-adjusted NOI; cross-check with P/FFO multiple.",
        inputs_echo=inputs,
    )
