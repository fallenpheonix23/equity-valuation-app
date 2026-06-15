"""Step 6 test: orchestrator assembles a report with injected fake providers.

No network: fake EDGAR/yfinance providers return canned data so we exercise the
full fetch->classify->WACC->DCF->comps->confidence->price-target pipeline and
assert the report wires together and the gating behaves.
"""

from datetime import date

import pytest

from app.schema.company import CompanyProfile
from app.schema.market import BetaResult, MarketData
from app.schema.normalized import AnnualFinancials, NormalizedFinancials
from app.schema.report import AssumptionOverrides
from app.valuation.orchestrator import build_valuation_report


def _period(fy, *, revenue, ca, cl, cash):
    p = AnnualFinancials(fiscal_year=fy, period_end=date(fy, 12, 31))
    p.income_statement.revenue = revenue
    p.income_statement.operating_income = 200.0
    p.income_statement.net_income = 150.0
    p.income_statement.pretax_income = 200.0
    p.income_statement.income_tax_expense = 50.0
    p.cash_flow.operating_cash_flow = 180.0
    p.cash_flow.capital_expenditures = 60.0
    p.cash_flow.depreciation_amortization = 50.0
    p.balance_sheet.total_current_assets = ca
    p.balance_sheet.total_current_liabilities = cl
    p.balance_sheet.cash_and_equivalents = cash
    p.balance_sheet.short_term_investments = 0.0
    p.balance_sheet.short_term_debt = 0.0
    p.balance_sheet.total_debt = 200.0
    p.balance_sheet.total_equity = 500.0
    p.balance_sheet.total_assets = 900.0
    p.compute_missing()
    return p


class FakeEdgar:
    def get_company_profile(self, ticker):
        return CompanyProfile(ticker=ticker.upper(), cik="0000000001",
                              name=f"{ticker.upper()} Inc.", sic=3571,
                              sic_description="Electronic Computers")

    def get_financials(self, ticker):
        return NormalizedFinancials(
            ticker=ticker.upper(), cik="0000000001", company_name=f"{ticker.upper()} Inc.",
            currency="USD", source="FAKE",
            fiscal_periods=[
                _period(2024, revenue=1000.0, ca=400.0, cl=200.0, cash=100.0),
                _period(2023, revenue=900.0, ca=380.0, cl=190.0, cash=90.0),
            ],
        )


class FakeYF:
    def get_market_data(self, ticker):
        return MarketData(
            ticker=ticker.upper(), price=100.0, shares_outstanding=100.0, market_cap=10000.0,
            currency="USD", fifty_two_week_low=70.0, fifty_two_week_high=130.0,
            beta=BetaResult(beta=1.1, method="fake", observations=59, r_squared=0.5),
        )


def _report():
    # Override rf to avoid the ^TNX network call; everything else computed.
    return build_valuation_report(
        "AAPL", overrides=AssumptionOverrides(risk_free_rate=0.04),
        edgar=FakeEdgar(), yfinance=FakeYF(),
    )


def test_report_assembles_with_dcf_and_comps():
    r = _report()
    assert r.company_name == "AAPL Inc."
    assert r.sector_classification.dcf_applicable is True
    assert r.dcf_status == "DCF_APPLICABLE"
    assert r.dcf is not None and r.dcf.value_per_share is not None and r.dcf.value_per_share > 0
    assert r.comps is not None
    # peers reuse the same canned data, so comps imply ~ the target's own price (100).
    assert r.comps.comps_value_base == pytest.approx(100.0, rel=0.05)
    assert r.fcff_components.fcff == pytest.approx(140.0)  # 200*(1-0.25)+50-60-0


def test_price_target_not_suppressed_when_confident():
    r = _report()
    assert r.confidence.score >= 60
    assert r.price_target.suppressed is False
    assert r.price_target.value_per_share is not None
    assert r.price_target.direction in {"undervalued", "overvalued", "fairly_valued"}


def test_overrides_change_wacc_and_growth():
    r = build_valuation_report(
        "AAPL",
        overrides=AssumptionOverrides(risk_free_rate=0.04, wacc=0.08,
                                      initial_growth=0.15, terminal_growth=0.03),
        edgar=FakeEdgar(), yfinance=FakeYF(),
    )
    assert r.assumptions.wacc_used == 0.08
    assert r.projection.growth_rates[0] == pytest.approx(0.15)
    assert r.projection.growth_rates[-1] == pytest.approx(0.03)
