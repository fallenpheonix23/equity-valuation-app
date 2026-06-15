"""yfinance-backed fundamentals provider (for non-EDGAR markets, e.g. NSE/BSE).

EDGAR only covers US SEC filers, so for Indian (``.NS`` / ``.BO``) and other
international tickers we normalize yfinance's financial statements into the same
:class:`~app.schema.normalized.NormalizedFinancials` schema. The valuation engine
is unchanged — this is just another adapter behind the provider interface.

yfinance's statement data is less granular and less audited than EDGAR XBRL, so
expect more ``missing`` fields and a correspondingly lower confidence score.

The normalization (``normalize_yf_statements``) is a pure function of pandas
DataFrames so it is unit-testable without network access.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

import pandas as pd

from app.providers.base import (
    DataProvider,
    ProviderError,
    ProviderNotSupported,
    TickerNotFound,
)
from app.providers.edgar import _derive  # reuse gross-profit / total-debt derivation
from app.schema.company import CompanyProfile
from app.schema.normalized import CANONICAL_FIELDS, AnnualFinancials, NormalizedFinancials

# canonical field -> prioritized yfinance row labels.
_INCOME_LABELS: dict[str, list[str]] = {
    "revenue": ["Total Revenue", "Operating Revenue"],
    "cost_of_revenue": ["Cost Of Revenue", "Reconciled Cost Of Revenue"],
    "gross_profit": ["Gross Profit"],
    "operating_income": ["Operating Income", "Total Operating Income As Reported", "EBIT"],
    "interest_expense": ["Interest Expense", "Interest Expense Non Operating"],
    "pretax_income": ["Pretax Income"],
    "income_tax_expense": ["Tax Provision", "Income Tax Expense"],
    "net_income": ["Net Income", "Net Income Common Stockholders"],
    "depreciation_amortization": ["Reconciled Depreciation"],
}
_CASHFLOW_LABELS: dict[str, list[str]] = {
    "operating_cash_flow": ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"],
    "capital_expenditures": ["Capital Expenditure", "Purchase Of PPE"],
    "depreciation_amortization": ["Depreciation And Amortization", "Depreciation Amortization Depletion", "Depreciation"],
    "dividends_paid": ["Cash Dividends Paid", "Common Stock Dividend Paid"],
}
_BALANCE_LABELS: dict[str, list[str]] = {
    "cash_and_equivalents": ["Cash And Cash Equivalents", "Cash Financial"],
    "short_term_investments": ["Other Short Term Investments", "Short Term Investments"],
    "total_current_assets": ["Current Assets", "Total Current Assets"],
    "total_current_liabilities": ["Current Liabilities", "Total Current Liabilities"],
    "short_term_debt": ["Current Debt", "Current Debt And Capital Lease Obligation"],
    "long_term_debt": ["Long Term Debt", "Long Term Debt And Capital Lease Obligation"],
    "total_debt": ["Total Debt"],
    "total_equity": ["Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"],
    "total_assets": ["Total Assets"],
}
# Fields reported by yfinance as negative cash outflows but stored as positive magnitudes.
_ABS_FIELDS = {"capital_expenditures", "dividends_paid"}


def _series_for(df: Optional[pd.DataFrame], labels: list[str]) -> dict[date, float]:
    """Return ``{period_end -> value}`` for the first matching label in ``df``."""
    if df is None or df.empty:
        return {}
    for label in labels:
        if label in df.index:
            out: dict[date, float] = {}
            row = df.loc[label]
            for col, val in row.items():
                if val is None or pd.isna(val):
                    continue
                try:
                    end = pd.Timestamp(col).date()
                except (ValueError, TypeError):
                    continue
                out[end] = float(val)
            if out:
                return out
    return {}


def normalize_yf_statements(
    ticker: str,
    income_df: Optional[pd.DataFrame],
    balance_df: Optional[pd.DataFrame],
    cashflow_df: Optional[pd.DataFrame],
    *,
    currency: str = "INR",
    company_name: Optional[str] = None,
    max_years: int = 5,
) -> NormalizedFinancials:
    """Normalize yfinance statement DataFrames into the common schema (pure)."""
    groups = [
        ("income_statement", _INCOME_LABELS, income_df),
        ("cash_flow", _CASHFLOW_LABELS, cashflow_df),
        ("balance_sheet", _BALANCE_LABELS, balance_df),
    ]
    # Pre-extract every field's per-date series once.
    extracted: dict[tuple[str, str], dict[date, float]] = {}
    for stmt_attr, label_map, df in groups:
        for field, labels in label_map.items():
            extracted[(stmt_attr, field)] = _series_for(df, labels)

    # Anchor periods on revenue / operating income / net income end dates.
    ends: set[date] = set()
    for field in ("revenue", "operating_income", "net_income"):
        ends.update(extracted[("income_statement", field)].keys())
    selected = sorted(ends, reverse=True)[:max_years]

    periods: list[AnnualFinancials] = []
    for end in selected:
        period = AnnualFinancials(fiscal_year=end.year, period_end=end)
        for stmt_attr, label_map, df in groups:
            stmt = getattr(period, stmt_attr)
            for field in label_map:
                series = extracted[(stmt_attr, field)]
                if end in series:
                    value = series[end]
                    if field in _ABS_FIELDS:
                        value = abs(value)
                    setattr(stmt, field, value)
                    period.provenance[f"{stmt_attr}.{field}"] = f"yfinance:{field}"
        _derive(period)
        period.compute_missing()
        periods.append(period)

    return NormalizedFinancials(
        ticker=ticker.upper(), cik=None, company_name=company_name,
        currency=currency or "INR", source="YFINANCE", fiscal_periods=periods,
    )


def _scale_financials(nf: NormalizedFinancials, rate: float) -> None:
    """Multiply every monetary line item by ``rate`` (currency conversion, in place)."""
    for period in nf.fiscal_periods:
        for stmt_attr, field in CANONICAL_FIELDS:
            stmt = getattr(period, stmt_attr)
            val = getattr(stmt, field)
            if val is not None:
                setattr(stmt, field, val * rate)


class YFinanceFundamentalsProvider(DataProvider):
    """Fundamentals (and profile) for non-EDGAR markets, via yfinance."""

    name = "YFINANCE_FUNDAMENTALS"

    def get_financials(self, ticker: str) -> NormalizedFinancials:
        try:
            import yfinance as yf

            t = yf.Ticker(ticker)
            income = t.income_stmt
            balance = t.balance_sheet
            cashflow = t.cashflow
        except Exception as exc:
            raise ProviderError(f"yfinance fundamentals failed for {ticker!r}: {exc}") from exc

        empty = all(df is None or df.empty for df in (income, balance, cashflow))
        if empty:
            raise TickerNotFound(f"No fundamentals found for {ticker!r} on yfinance.")

        stmt_ccy, name = self._currency_and_name(ticker)   # currency of the statements
        price_ccy = self._price_currency(ticker)           # currency of the quoted price
        nf = normalize_yf_statements(ticker, income, balance, cashflow,
                                     currency=stmt_ccy or price_ccy or "INR", company_name=name)
        if not nf.fiscal_periods:
            raise TickerNotFound(f"No usable fiscal periods for {ticker!r}.")

        # Some firms (e.g. Infosys) report statements in USD while quoting in INR.
        # Convert the statements to the PRICE currency so per-share value is
        # directly comparable to the market price (no currency mixing).
        if stmt_ccy and price_ccy and stmt_ccy.upper() != price_ccy.upper():
            rate = self._fx_rate(stmt_ccy, price_ccy)
            if rate:
                _scale_financials(nf, rate)
                nf.currency = price_ccy.upper()
        return nf

    def get_company_profile(self, ticker: str) -> CompanyProfile:
        """Profile from yfinance ``.info`` (sector/industry; no SIC outside the US)."""
        info: dict[str, Any] = {}
        try:
            import yfinance as yf

            info = yf.Ticker(ticker).info or {}
        except Exception:
            info = {}
        return CompanyProfile(
            ticker=ticker.upper(), cik=None,
            name=info.get("longName") or info.get("shortName"),
            sic=None, sic_description=None,
            sector=info.get("sector"), industry=info.get("industry"),
            exchange=info.get("exchange"),
            source="YFINANCE",
        )

    def _price_currency(self, ticker: str) -> Optional[str]:
        try:
            import yfinance as yf

            cur = getattr(yf.Ticker(ticker).fast_info, "currency", None)
            return str(cur).upper() if cur else None
        except Exception:
            return None

    def _fx_rate(self, from_ccy: str, to_ccy: str) -> Optional[float]:
        """Latest FX rate to convert ``from_ccy`` -> ``to_ccy`` (e.g. USD->INR)."""
        try:
            import yfinance as yf

            pair = f"{from_ccy.upper()}{to_ccy.upper()}=X"
            hist = yf.Ticker(pair).history(period="5d", interval="1d")
            if hist is None or hist.empty or "Close" not in hist:
                return None
            rate = float(hist["Close"].dropna().iloc[-1])
            return rate if rate > 0 else None
        except Exception:
            return None

    def _currency_and_name(self, ticker: str) -> tuple[Optional[str], Optional[str]]:
        try:
            import yfinance as yf

            t = yf.Ticker(ticker)
            cur = None
            try:
                cur = getattr(t.fast_info, "currency", None)
            except Exception:
                cur = None
            info = {}
            try:
                info = t.info or {}
            except Exception:
                info = {}
            cur = info.get("financialCurrency") or cur
            name = info.get("longName") or info.get("shortName")
            return cur, name
        except Exception:
            return None, None

    def get_market_data(self, ticker: str) -> dict:
        raise ProviderNotSupported("Use YFinanceProvider for market data.")

    def get_price_history(self, ticker: str, *args: Any, **kwargs: Any) -> Any:
        raise ProviderNotSupported("Use YFinanceProvider for price history.")
