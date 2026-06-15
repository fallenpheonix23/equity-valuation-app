"""yfinance-backed market-data provider.

Supplies the live-market half of the picture (price, shares outstanding,
52-week range, price history) and a **computed** equity beta. Per the design
brief we do NOT trust yfinance's ``beta`` field — beta is estimated by
regressing the stock's 5-year monthly total returns on the market index
(``^GSPC``) via OLS.

Fundamentals come from EDGAR, so :meth:`get_financials` is intentionally
unsupported here.

Quick manual check (build step 3)::

    python -m app.providers.yfinance_provider AAPL
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd
import yfinance as yf

from app.providers.base import DataProvider, ProviderError, ProviderNotSupported
from app.schema.market import BetaResult, MarketData

MARKET_INDEX = "^GSPC"
BETA_METHOD = "OLS slope, 5y monthly total returns vs ^GSPC"
MIN_BETA_OBSERVATIONS = 24  # require >=2y of monthly returns to report a beta


# ---------------------------------------------------------------------------
# Pure beta computation (no network) — unit-testable with synthetic series.
# ---------------------------------------------------------------------------

def compute_beta(
    stock_prices: pd.Series,
    market_prices: pd.Series,
    *,
    market_index: str = MARKET_INDEX,
    min_observations: int = MIN_BETA_OBSERVATIONS,
) -> BetaResult:
    """Estimate beta = cov(stock, market) / var(market) from price series.

    Inputs are price (level) series indexed by date. They are converted to
    simple returns, inner-joined on date, and regressed. Returns a
    :class:`BetaResult`; when there is insufficient or degenerate data, ``beta``
    is ``None`` with an explanatory ``note`` (never a fabricated number).
    """
    base = BetaResult(method=BETA_METHOD, market_index=market_index)

    if stock_prices is None or market_prices is None or stock_prices.empty or market_prices.empty:
        base.note = "No price history available."
        return base

    stock_ret = stock_prices.sort_index().pct_change()
    market_ret = market_prices.sort_index().pct_change()
    paired = pd.concat([stock_ret, market_ret], axis=1, join="inner").dropna()
    paired.columns = ["stock", "market"]

    n = len(paired)
    base.observations = n
    if n < min_observations:
        base.note = f"Insufficient data: {n} monthly returns (< {min_observations})."
        return base

    market_var = float(paired["market"].var(ddof=1))
    if market_var == 0.0 or np.isnan(market_var):
        base.note = "Market return variance is zero/undefined; beta not estimable."
        return base

    cov = float(paired["stock"].cov(paired["market"]))
    beta = cov / market_var
    corr = float(paired["stock"].corr(paired["market"]))

    base.beta = beta
    base.r_squared = corr * corr if not np.isnan(corr) else None
    return base


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------

def _safe_float(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        f = float(value)
        return f if np.isfinite(f) else None
    except (TypeError, ValueError):
        return None


class YFinanceProvider(DataProvider):
    """Market data + price history + computed beta, via yfinance/Yahoo."""

    name = "YFINANCE"

    def __init__(self, market_index: str = MARKET_INDEX):
        self._market_index = market_index

    # --- price history -----------------------------------------------------
    def get_price_history(
        self,
        ticker: str,
        *,
        period: str = "5y",
        interval: str = "1mo",
    ) -> pd.Series:
        """Return a date-indexed Series of adjusted close prices.

        ``auto_adjust=True`` folds splits and dividends into Close, giving a
        total-return series suitable for beta regression.
        """
        try:
            hist = yf.Ticker(ticker).history(
                period=period, interval=interval, auto_adjust=True
            )
        except Exception as exc:  # yfinance raises a grab-bag of errors
            raise ProviderError(f"yfinance price history failed for {ticker!r}: {exc}") from exc
        if hist is None or hist.empty or "Close" not in hist:
            return pd.Series(dtype="float64")
        return hist["Close"].dropna()

    # --- market data -------------------------------------------------------
    def get_market_data(self, ticker: str) -> MarketData:
        """Assemble a current market snapshot, including computed beta.

        Degrades gracefully: any field that can't be fetched stays ``None`` and
        beta carries a note. Never raises on a thin/halted ticker.
        """
        ticker_u = ticker.strip().upper()
        price = shares = mcap = year_high = year_low = None
        currency = None

        try:
            fi = yf.Ticker(ticker_u).fast_info
            price = _safe_float(getattr(fi, "last_price", None))
            shares = _safe_float(getattr(fi, "shares", None))
            mcap = _safe_float(getattr(fi, "market_cap", None))
            year_high = _safe_float(getattr(fi, "year_high", None))
            year_low = _safe_float(getattr(fi, "year_low", None))
            cur = getattr(fi, "currency", None)
            currency = str(cur) if cur else None
        except Exception:
            # fast_info can fail entirely for obscure/halted tickers.
            pass

        # Fallback to the slower .info dict when fast_info is missing fields
        # (common for BSE numeric codes like 500325.BO).
        if price is None or shares is None or currency is None:
            try:
                info = yf.Ticker(ticker_u).info or {}
                price = price if price is not None else _safe_float(
                    info.get("currentPrice") or info.get("regularMarketPrice"))
                shares = shares if shares is not None else _safe_float(info.get("sharesOutstanding"))
                currency = currency or (str(info["currency"]) if info.get("currency") else None)
                if mcap is None:
                    mcap = _safe_float(info.get("marketCap"))
            except Exception:
                pass

        # market_cap fallback from price * shares when not directly available.
        if mcap is None and price is not None and shares is not None:
            mcap = price * shares

        # Beta: regress 5y monthly returns vs the market index.
        try:
            stock_hist = self.get_price_history(ticker_u, period="5y", interval="1mo")
            market_hist = self.get_price_history(self._market_index, period="5y", interval="1mo")
            beta = compute_beta(stock_hist, market_hist, market_index=self._market_index)
        except ProviderError as exc:
            beta = BetaResult(method=BETA_METHOD, market_index=self._market_index, note=str(exc))

        # 52-week range fallback from 1y daily history if fast_info lacked it.
        if year_high is None or year_low is None:
            try:
                daily = self.get_price_history(ticker_u, period="1y", interval="1d")
                if not daily.empty:
                    year_high = year_high if year_high is not None else _safe_float(daily.max())
                    year_low = year_low if year_low is not None else _safe_float(daily.min())
            except ProviderError:
                pass

        return MarketData(
            ticker=ticker_u,
            source=self.name,
            currency=currency,
            price=price,
            shares_outstanding=shares,
            market_cap=mcap,
            fifty_two_week_high=year_high,
            fifty_two_week_low=year_low,
            beta=beta,
        )

    # --- fundamentals: not served here ------------------------------------
    def get_financials(self, ticker: str):
        raise ProviderNotSupported(
            "YFinanceProvider does not supply normalized fundamentals; use EdgarProvider."
        )


def _demo(ticker: str = "AAPL") -> None:
    md = YFinanceProvider().get_market_data(ticker)
    print(md.model_dump_json(indent=2))
    b = md.beta
    print(
        f"\n[summary] {md.ticker} price={md.price} {md.currency} "
        f"shares={md.shares_outstanding} mcap={md.market_cap}"
    )
    print(f"[summary] 52wk range: {md.fifty_two_week_low} - {md.fifty_two_week_high}")
    print(
        f"[summary] beta={b.beta} r2={b.r_squared} n={b.observations} "
        f"({b.method}){' note='+b.note if b.note else ''}"
    )


if __name__ == "__main__":
    import sys

    _demo(sys.argv[1] if len(sys.argv) > 1 else "AAPL")
