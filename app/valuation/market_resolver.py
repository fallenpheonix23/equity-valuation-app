"""Resolve a ticker to its market/region and the region-specific inputs.

Determines, from the ticker suffix, which fundamentals source to use, the market
index for the beta regression, the reporting currency + symbol, the country (for
Damodaran ERP/tax), and a default risk-free rate when no live source exists.

Supported in v1:

* **US** — plain tickers (e.g. ``AAPL``): EDGAR fundamentals, ``^GSPC``, USD,
  risk-free from ``^TNX``.
* **India NSE** — ``.NS`` suffix (e.g. ``RELIANCE.NS``): yfinance fundamentals,
  ``^NSEI`` (Nifty 50), INR.
* **India BSE** — ``.BO`` suffix (e.g. ``500325.BO``): yfinance fundamentals,
  ``^BSESN`` (Sensex), INR.

Adding another market = one more branch here plus (if needed) a new adapter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# India 10Y G-Sec yield proxy. There is no free, no-key live source wired in yet,
# so we use a sensible default and flag it. TODO: add an RBI/FRED adapter.
_INDIA_RISK_FREE = 0.069

_CURRENCY_SYMBOL = {"USD": "$", "INR": "₹", "GBP": "£", "EUR": "€"}


@dataclass(frozen=True)
class MarketSpec:
    region: str            # "US" | "IN"
    exchange: str          # "US" | "NSE" | "BSE"
    country: str           # Damodaran country key
    currency: str          # reporting currency code
    currency_symbol: str
    market_index: str      # benchmark for beta regression
    uses_edgar: bool       # EDGAR fundamentals vs yfinance fundamentals
    default_risk_free: Optional[float]  # None -> fetch live (^TNX); else use this
    risk_free_label: str
    note: Optional[str] = None


def currency_symbol(code: Optional[str]) -> str:
    """Return a display symbol for a currency code (defaults to the code itself)."""
    if not code:
        return "$"
    return _CURRENCY_SYMBOL.get(code.upper(), code.upper() + " ")


def resolve_market(ticker: str) -> MarketSpec:
    """Infer the market/region for a ticker from its suffix."""
    t = ticker.strip().upper()
    if t.endswith(".NS"):
        return MarketSpec(
            region="IN", exchange="NSE", country="India", currency="INR",
            currency_symbol="₹", market_index="^NSEI", uses_edgar=False,
            default_risk_free=_INDIA_RISK_FREE,
            risk_free_label="India 10Y G-Sec (default proxy)",
            note="Indian listing: fundamentals via yfinance; cost-of-capital uses India ERP/tax.",
        )
    if t.endswith(".BO"):
        return MarketSpec(
            region="IN", exchange="BSE", country="India", currency="INR",
            currency_symbol="₹", market_index="^BSESN", uses_edgar=False,
            default_risk_free=_INDIA_RISK_FREE,
            risk_free_label="India 10Y G-Sec (default proxy)",
            note="Indian listing: fundamentals via yfinance; cost-of-capital uses India ERP/tax.",
        )
    return MarketSpec(
        region="US", exchange="US", country="United States", currency="USD",
        currency_symbol="$", market_index="^GSPC", uses_edgar=True,
        default_risk_free=None, risk_free_label="yfinance ^TNX",
    )
