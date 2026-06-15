"""Market-data schema (currency-aware), produced by market-data providers.

Kept separate from ``normalized.py`` (fundamentals) but following the same
rules: values are ``Optional`` and absent data is ``None`` with an explanatory
note — never fabricated. The CAPM/WACC step consumes ``MarketData.beta`` and
market-value weights from here.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field


class BetaResult(BaseModel):
    """Equity beta estimated by OLS regression (NOT yfinance's beta field).

    ``beta = cov(stock_returns, market_returns) / var(market_returns)``,
    measured on 5y monthly total returns vs the market index. ``r_squared`` and
    ``observations`` let downstream code judge reliability.
    """

    beta: Optional[float] = Field(None, description="Regression slope; None if not estimable.")
    method: str = Field(..., description="How beta was computed, for auditability.")
    market_index: str = Field("^GSPC", description="Benchmark used as the market return.")
    observations: int = Field(0, description="Number of paired monthly return observations.")
    r_squared: Optional[float] = Field(None, description="Goodness of fit of the regression.")
    note: Optional[str] = Field(None, description="Set when beta is missing/low-confidence.")


class MarketData(BaseModel):
    """Current market snapshot for a ticker."""

    ticker: str
    source: str = Field("YFINANCE", description="Originating provider.")
    currency: Optional[str] = Field(None, description="Trading/quote currency.")
    price: Optional[float] = Field(None, description="Latest trade price.")
    shares_outstanding: Optional[float] = Field(None, description="Shares outstanding (absolute count).")
    market_cap: Optional[float] = Field(None, description="price * shares_outstanding when both present.")
    fifty_two_week_high: Optional[float] = Field(None, description="Trailing 52-week high (football-field input).")
    fifty_two_week_low: Optional[float] = Field(None, description="Trailing 52-week low (football-field input).")
    beta: BetaResult = Field(..., description="Computed regression beta and its diagnostics.")
    as_of: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
