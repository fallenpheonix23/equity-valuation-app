"""Abstract data-provider interface.

The valuation engine depends only on this interface and on
``app.schema.normalized``. Concrete adapters (EDGAR, yfinance, and later
TwelveData/Finnhub/FMP for global coverage) implement these methods and emit
the single normalized schema — so adding a source never touches the engine.

Not every provider serves every method. EDGAR supplies fundamentals but no live
market data; yfinance supplies market data and price history but not normalized
fundamentals. Methods a provider cannot serve raise :class:`ProviderError`
(subclass :class:`ProviderNotSupported`).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from app.schema.normalized import NormalizedFinancials


class ProviderError(RuntimeError):
    """Base class for provider failures (network, parsing, missing data)."""


class ProviderNotSupported(ProviderError):
    """Raised when a provider does not implement a given capability."""


class TickerNotFound(ProviderError):
    """Raised when a ticker cannot be resolved by the provider."""


class DataProvider(ABC):
    """Abstract source of company data, normalized to a common schema."""

    #: Short identifier recorded on outputs, e.g. ``"EDGAR"``.
    name: str = "base"

    @abstractmethod
    def get_financials(self, ticker: str) -> NormalizedFinancials:
        """Return normalized historical financial statements for ``ticker``."""
        raise NotImplementedError

    @abstractmethod
    def get_market_data(self, ticker: str) -> dict[str, Any]:
        """Return current market data (price, shares outstanding, etc.).

        Implemented by YFinanceProvider in build step 3.
        """
        raise NotImplementedError

    @abstractmethod
    def get_price_history(self, ticker: str, *args: Any, **kwargs: Any) -> Any:
        """Return historical price series (for beta regression, 52-week range).

        Implemented by YFinanceProvider in build step 3.
        """
        raise NotImplementedError
