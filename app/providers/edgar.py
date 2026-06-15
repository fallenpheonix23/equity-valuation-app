"""SEC EDGAR data provider.

Fetches fundamentals from the EDGAR ``companyfacts`` XBRL API and normalizes
them into :class:`~app.schema.normalized.NormalizedFinancials`.

Compliance / robustness:
* Sends the descriptive ``User-Agent`` required by SEC fair-access policy.
* Throttles client-side below the 10 req/sec limit.
* Caches responses on disk (24h TTL) and falls back to a stale cache on
  network errors, so a transient outage never crashes a report.

Normalization never fabricates: each canonical line item is filled from a
prioritized list of us-gaap concept tags, and anything unfound stays ``None``
and is recorded in the period's ``missing`` list.

Quick manual check (build step 2)::

    python -m app.providers.edgar AAPL
"""

from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

from app.config import Settings, get_settings
from app.providers.base import (
    DataProvider,
    ProviderError,
    ProviderNotSupported,
    TickerNotFound,
)
from app.schema.company import CompanyProfile
from app.schema.normalized import AnnualFinancials, NormalizedFinancials

# ---------------------------------------------------------------------------
# Concept maps: canonical field -> prioritized list of us-gaap XBRL tags.
# First tag that has a value for a given fiscal-year-end wins.
# ---------------------------------------------------------------------------

# Durational (flow) concepts: income statement.
INCOME_CONCEPTS: dict[str, list[str]] = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
    ],
    "cost_of_revenue": [
        "CostOfGoodsAndServicesSold",
        "CostOfRevenue",
        "CostOfGoodsSold",
    ],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "interest_expense": [
        "InterestExpense",
        "InterestExpenseNonoperating",
        "InterestAndDebtExpense",
    ],
    "pretax_income": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ],
    "income_tax_expense": ["IncomeTaxExpenseBenefit"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "depreciation_amortization": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortization",
    ],
}

# Durational (flow) concepts: cash-flow statement.
CASHFLOW_CONCEPTS: dict[str, list[str]] = {
    "operating_cash_flow": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "capital_expenditures": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
    ],
    "depreciation_amortization": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "DepreciationAndAmortization",
        "Depreciation",
    ],
    "dividends_paid": [
        "PaymentsOfDividendsCommonStock",
        "PaymentsOfDividends",
    ],
}

# Instant (point-in-time) concepts: balance sheet.
BALANCE_CONCEPTS: dict[str, list[str]] = {
    "cash_and_equivalents": ["CashAndCashEquivalentsAtCarryingValue"],
    "short_term_investments": [
        "ShortTermInvestments",
        "MarketableSecuritiesCurrent",
        "AvailableForSaleSecuritiesCurrent",
    ],
    "total_current_assets": ["AssetsCurrent"],
    "total_current_liabilities": ["LiabilitiesCurrent"],
    "short_term_debt": [
        "DebtCurrent",
        "ShortTermBorrowings",
        "LongTermDebtCurrent",
        "CommercialPaper",
    ],
    "long_term_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "total_equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "total_assets": ["Assets"],
}

_ACCEPTED_FORMS = ("10-K", "10-K/A")
_MIN_ANNUAL_DAYS = 350  # full-year durational facts only


# ---------------------------------------------------------------------------
# Pure normalization (no network) — unit-testable with a synthetic payload.
# ---------------------------------------------------------------------------

def _extract_concept_series(
    gaap: dict[str, Any], concept: str, instant: bool
) -> dict[str, dict[str, Any]]:
    """Return ``{period_end -> fact}`` for one concept from annual filings.

    For durational concepts only full-year (>= ~350 day) facts are kept. When
    multiple filings report the same period end (e.g. restatements), the most
    recently *filed* value wins.
    """
    node = gaap.get(concept)
    if not node:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for unit_key, entries in node.get("units", {}).items():
        for e in entries:
            if e.get("form") not in _ACCEPTED_FORMS:
                continue
            end = e.get("end")
            val = e.get("val")
            if end is None or val is None:
                continue
            if not instant:
                start = e.get("start")
                if start is None:
                    continue
                try:
                    duration = (date.fromisoformat(end) - date.fromisoformat(start)).days
                except ValueError:
                    continue
                if duration < _MIN_ANNUAL_DAYS:
                    continue
            filed = e.get("filed", "")
            prev = out.get(end)
            if prev is None or filed >= prev["filed"]:
                out[end] = {
                    "val": val,
                    "fy": e.get("fy"),
                    "fp": e.get("fp"),
                    "filed": filed,
                    "unit": unit_key,
                }
    return out


def normalize_companyfacts(
    ticker: str,
    cik: Optional[str],
    payload: dict[str, Any],
    max_years: int = 5,
) -> NormalizedFinancials:
    """Normalize a raw EDGAR ``companyfacts`` payload.

    Pure function (no I/O) so it can be unit-tested with a hand-built payload.
    Selects the ``max_years`` most recent fiscal-year-ends (anchored on revenue
    / operating income / net income) and, for each, fills every canonical field
    from the first available concept tag. Derived values (gross profit, total
    debt) are computed only from present components and tagged as such.
    """
    facts = payload.get("facts", {})
    gaap = facts.get("us-gaap", {})
    entity = payload.get("entityName")

    series_cache: dict[tuple[str, bool], dict[str, dict[str, Any]]] = {}

    def series(concept: str, instant: bool) -> dict[str, dict[str, Any]]:
        key = (concept, instant)
        if key not in series_cache:
            series_cache[key] = _extract_concept_series(gaap, concept, instant)
        return series_cache[key]

    # --- Anchor the set of fiscal periods on revenue/op income/net income ---
    # We collect distinct period-END dates; the fiscal-year LABEL is derived
    # from the end date below (NOT from EDGAR's `fy`, which is the filing's
    # fiscal year and so mislabels restated comparatives, e.g. a FY2024 column
    # carried in the FY2025 10-K is tagged fy=2025).
    anchor_ends: set[str] = set()
    for concept in (
        INCOME_CONCEPTS["revenue"]
        + INCOME_CONCEPTS["operating_income"]
        + INCOME_CONCEPTS["net_income"]
    ):
        anchor_ends.update(series(concept, instant=False).keys())

    selected_ends = sorted(anchor_ends, reverse=True)[:max_years]

    currency: Optional[str] = None
    periods: list[AnnualFinancials] = []

    for end in selected_ends:
        period_end = date.fromisoformat(end)
        # Label by the calendar year in which the fiscal year ends.
        fiscal_year = period_end.year
        period = AnnualFinancials(fiscal_year=fiscal_year, period_end=period_end)

        for statement_attr, concept_map, instant in (
            ("income_statement", INCOME_CONCEPTS, False),
            ("cash_flow", CASHFLOW_CONCEPTS, False),
            ("balance_sheet", BALANCE_CONCEPTS, True),
        ):
            stmt = getattr(period, statement_attr)
            for field, concepts in concept_map.items():
                for concept in concepts:
                    fact = series(concept, instant).get(end)
                    if fact is None:
                        continue
                    setattr(stmt, field, float(fact["val"]))
                    period.provenance[f"{statement_attr}.{field}"] = concept
                    if currency is None and statement_attr == "income_statement":
                        currency = fact.get("unit")
                    break

        _derive(period)
        period.compute_missing()
        periods.append(period)

    return NormalizedFinancials(
        ticker=ticker.upper(),
        cik=cik,
        company_name=entity,
        currency=currency or "USD",
        source="EDGAR",
        fiscal_periods=periods,
        fetched_at=datetime.now(timezone.utc),
    )


def _derive(period: AnnualFinancials) -> None:
    """Fill derived fields from present components only (never fabricating)."""
    inc = period.income_statement
    bs = period.balance_sheet

    # Gross profit = revenue - cost of revenue, if not directly reported.
    if inc.gross_profit is None and inc.revenue is not None and inc.cost_of_revenue is not None:
        inc.gross_profit = inc.revenue - inc.cost_of_revenue
        period.provenance["income_statement.gross_profit"] = "computed(revenue-cost_of_revenue)"

    # Total debt = sum of present debt components (requires long-term debt at least).
    if bs.total_debt is None and bs.long_term_debt is not None:
        components = []
        total = 0.0
        if bs.short_term_debt is not None:
            total += bs.short_term_debt
            components.append("short_term_debt")
        total += bs.long_term_debt
        components.append("long_term_debt")
        bs.total_debt = total
        period.provenance["balance_sheet.total_debt"] = "computed(" + "+".join(components) + ")"


# ---------------------------------------------------------------------------
# HTTP client: caching + rate limiting
# ---------------------------------------------------------------------------

class _EdgarHTTP:
    """Thin httpx wrapper with disk caching and client-side throttling."""

    TICKER_MAP_URL = "https://www.sec.gov/files/company_tickers.json"
    COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
    CACHE_TTL_SECONDS = 24 * 3600

    def __init__(self, settings: Settings):
        self._settings = settings
        self._cache_dir: Path = settings.cache_dir / "edgar"
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._min_interval = 1.0 / max(1, settings.edgar_rate_limit_per_sec)
        self._lock = threading.Lock()
        self._last_request = 0.0
        self._client = httpx.Client(
            timeout=30.0,
            headers={
                "User-Agent": settings.edgar_user_agent,
                "Accept-Encoding": "gzip, deflate",
            },
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def _throttle(self) -> None:
        with self._lock:
            wait = self._min_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()

    def _cached_get_json(self, url: str, cache_name: str) -> dict[str, Any]:
        path = self._cache_dir / cache_name
        fresh = path.exists() and (time.time() - path.stat().st_mtime) < self.CACHE_TTL_SECONDS
        if fresh:
            return json.loads(path.read_text())

        self._throttle()
        try:
            resp = self._client.get(url)
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            # Graceful degradation: serve a stale cache rather than crash.
            if path.exists():
                return json.loads(path.read_text())
            raise ProviderError(f"EDGAR request failed for {url}: {exc}") from exc

        path.write_text(json.dumps(data))
        return data

    def get_ticker_map(self) -> dict[str, Any]:
        return self._cached_get_json(self.TICKER_MAP_URL, "company_tickers.json")

    def get_companyfacts(self, cik10: str) -> dict[str, Any]:
        url = self.COMPANYFACTS_URL.format(cik=cik10)
        return self._cached_get_json(url, f"companyfacts_CIK{cik10}.json")

    def get_submissions(self, cik10: str) -> dict[str, Any]:
        url = self.SUBMISSIONS_URL.format(cik=cik10)
        return self._cached_get_json(url, f"submissions_CIK{cik10}.json")


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------

class EdgarProvider(DataProvider):
    """Fundamentals provider backed by SEC EDGAR companyfacts."""

    name = "EDGAR"

    def __init__(self, settings: Optional[Settings] = None, http: Optional[_EdgarHTTP] = None):
        self._settings = settings or get_settings()
        self._http = http or _EdgarHTTP(self._settings)

    def resolve_cik(self, ticker: str) -> tuple[str, Optional[str]]:
        """Resolve a US ticker to a 10-digit zero-padded CIK and company title."""
        ticker_u = ticker.strip().upper()
        ticker_map = self._http.get_ticker_map()
        for row in ticker_map.values():
            if str(row.get("ticker", "")).upper() == ticker_u:
                cik10 = f"{int(row['cik_str']):010d}"
                return cik10, row.get("title")
        raise TickerNotFound(f"Ticker {ticker_u!r} not found in SEC company_tickers list.")

    def get_financials(self, ticker: str) -> NormalizedFinancials:
        cik10, title = self.resolve_cik(ticker)
        payload = self._http.get_companyfacts(cik10)
        normalized = normalize_companyfacts(ticker, cik10, payload)
        if normalized.company_name is None:
            normalized.company_name = title
        return normalized

    def get_company_profile(self, ticker: str) -> CompanyProfile:
        """Fetch classification metadata (SIC, name, exchange) for sector routing."""
        cik10, title = self.resolve_cik(ticker)
        subs = self._http.get_submissions(cik10)
        sic_raw = subs.get("sic")
        try:
            sic = int(sic_raw) if sic_raw not in (None, "") else None
        except (TypeError, ValueError):
            sic = None
        exchanges = subs.get("exchanges") or []
        return CompanyProfile(
            ticker=ticker.upper(),
            cik=cik10,
            name=subs.get("name") or title,
            sic=sic,
            sic_description=subs.get("sicDescription") or None,
            exchange=exchanges[0] if exchanges else None,
            fiscal_year_end=subs.get("fiscalYearEnd") or None,
        )

    # EDGAR does not serve live market data or price history (see YFinanceProvider).
    def get_market_data(self, ticker: str) -> dict[str, Any]:
        raise ProviderNotSupported("EDGAR does not provide market data; use YFinanceProvider.")

    def get_price_history(self, ticker: str, *args: Any, **kwargs: Any) -> Any:
        raise ProviderNotSupported("EDGAR does not provide price history; use YFinanceProvider.")


def _demo(ticker: str = "AAPL") -> None:
    """Fetch and print a normalized object (build-step-2 smoke check)."""
    provider = EdgarProvider()
    normalized = provider.get_financials(ticker)
    print(normalized.model_dump_json(indent=2))
    latest = normalized.latest
    if latest is not None:
        print(
            f"\n[summary] {normalized.company_name} ({normalized.ticker}) "
            f"CIK={normalized.cik} currency={normalized.currency}",
        )
        print(f"[summary] fiscal years parsed: {normalized.fiscal_years}")
        print(
            f"[summary] latest FY{latest.fiscal_year} completeness="
            f"{latest.completeness:.0%}  missing={latest.missing}"
        )


if __name__ == "__main__":
    import sys

    _demo(sys.argv[1] if len(sys.argv) > 1 else "AAPL")
