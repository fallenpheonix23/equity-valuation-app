"""Step: India (NSE/BSE) support — market resolver, yf normalization, sector text.

All no-network: yfinance statements are simulated with hand-built DataFrames.
"""

from datetime import date

import pandas as pd
import pytest

from app.engine.sector_router import SectorGroup, classify, classify_text
from app.providers.yf_fundamentals import normalize_yf_statements
from app.valuation.market_resolver import currency_symbol, resolve_market


# --- market resolver -------------------------------------------------------

@pytest.mark.parametrize("ticker,region,exch,cur,idx,edgar", [
    ("AAPL", "US", "US", "USD", "^GSPC", True),
    ("RELIANCE.NS", "IN", "NSE", "INR", "^NSEI", False),
    ("500325.BO", "IN", "BSE", "INR", "^BSESN", False),
    ("infy.ns", "IN", "NSE", "INR", "^NSEI", False),  # case-insensitive
])
def test_resolve_market(ticker, region, exch, cur, idx, edgar):
    s = resolve_market(ticker)
    assert s.region == region
    assert s.exchange == exch
    assert s.currency == cur
    assert s.market_index == idx
    assert s.uses_edgar is edgar


def test_us_uses_live_risk_free_india_uses_default():
    assert resolve_market("AAPL").default_risk_free is None        # -> ^TNX
    assert resolve_market("INFY.NS").default_risk_free is not None  # default proxy


def test_currency_symbol():
    assert currency_symbol("USD") == "$"
    assert currency_symbol("INR") == "₹"
    assert currency_symbol("ZZZ") == "ZZZ "


# --- sector classification by text (no SIC) --------------------------------

def test_classify_text():
    assert classify_text("Financial Services", "Banks - Regional") is SectorGroup.BANK
    assert classify_text("Real Estate", "REIT - Diversified") is SectorGroup.REIT
    assert classify_text("Financial", "Insurance - Life") is SectorGroup.INSURANCE
    assert classify_text("Technology", "Software") is SectorGroup.STANDARD
    assert classify_text(None, None) is SectorGroup.UNKNOWN


def test_classify_uses_text_when_no_sic():
    c = classify(sic=None, sector_hint="Financial Services", industry_hint="Banks - Regional")
    assert c.sector_group is SectorGroup.BANK
    assert c.dcf_applicable is False


# --- yfinance statement normalization --------------------------------------

def _df(rows: dict[str, list[float]], dates: list[str]) -> pd.DataFrame:
    cols = [pd.Timestamp(d) for d in dates]
    return pd.DataFrame({lab: vals for lab, vals in rows.items()}).T.set_axis(cols, axis=1)


def test_normalize_yf_statements():
    dates = ["2025-03-31", "2024-03-31"]
    income = _df({
        "Total Revenue": [1200.0, 1000.0],
        "Operating Income": [320.0, 250.0],
        "Net Income": [260.0, 200.0],
        "Pretax Income": [330.0, 260.0],
        "Tax Provision": [70.0, 60.0],
        "Reconciled Depreciation": [40.0, 35.0],
    }, dates)
    balance = _df({
        "Total Assets": [5500.0, 5000.0],
        "Current Assets": [400.0, 380.0],
        "Current Liabilities": [200.0, 190.0],
        "Total Debt": [800.0, 820.0],
        "Cash And Cash Equivalents": [300.0, 250.0],
        "Stockholders Equity": [3000.0, 2800.0],
    }, dates)
    cashflow = _df({
        "Operating Cash Flow": [400.0, 350.0],
        "Capital Expenditure": [-90.0, -80.0],   # yfinance reports negative
        "Depreciation And Amortization": [50.0, 45.0],
        "Cash Dividends Paid": [-30.0, -25.0],
    }, dates)

    nf = normalize_yf_statements("INFY.NS", income, balance, cashflow,
                                 currency="INR", company_name="Infosys")
    assert nf.currency == "INR"
    assert nf.source == "YFINANCE"
    assert nf.fiscal_years == [2025, 2024]
    p = nf.latest
    assert p.income_statement.revenue == 1200.0
    assert p.income_statement.operating_income == 320.0
    assert p.cash_flow.capital_expenditures == 90.0   # stored positive
    assert p.cash_flow.dividends_paid == 30.0          # stored positive
    assert p.balance_sheet.total_debt == 800.0
    assert p.balance_sheet.cash_and_equivalents == 300.0
    # gross profit not reported and cost missing -> stays None (never fabricated)
    assert p.income_statement.gross_profit is None
