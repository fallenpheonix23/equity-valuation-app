"""Step 5 tests: sector router, comps math, confidence scoring (no network)."""

import pytest

from app.engine.comps import (
    MultipleStat,
    PeerMetrics,
    imply_from_multiple,
    run_comps,
    summarize_multiple,
)
from app.engine.confidence import build_confidence
from app.engine.sector_router import (
    DCFStatus,
    SectorGroup,
    classify,
    classify_sic,
)


# --- Sector router ---------------------------------------------------------

@pytest.mark.parametrize("sic,group", [
    (3571, SectorGroup.STANDARD),   # Electronic computers (AAPL)
    (6021, SectorGroup.BANK),       # National commercial banks (JPM)
    (6311, SectorGroup.INSURANCE),  # Life insurance
    (6798, SectorGroup.REIT),       # REITs (O)
    (None, SectorGroup.UNKNOWN),
])
def test_classify_sic(sic, group):
    assert classify_sic(sic) is group


def test_bank_not_applicable_with_alt_method():
    c = classify(sic=6021, sic_description="National Commercial Banks")
    assert c.dcf_applicable is False
    assert c.dcf_status is DCFStatus.NOT_APPLICABLE
    assert "DCF_NOT_APPLICABLE" in c.flags
    assert "P/B-vs-ROE" in c.recommended_alt_method


def test_reit_not_applicable():
    c = classify(sic=6798)
    assert c.dcf_applicable is False
    assert c.sector_group is SectorGroup.REIT
    assert "FFO" in c.recommended_alt_method


def test_standard_applies_dcf():
    c = classify(sic=3571, latest_revenue=400e9)
    assert c.dcf_applicable is True
    assert c.dcf_status is DCFStatus.APPLICABLE


def test_pre_revenue_low_confidence():
    c = classify(sic=2836, latest_revenue=0.0)  # biotech, pre-revenue
    assert c.dcf_applicable is True
    assert c.dcf_status is DCFStatus.LOW_CONFIDENCE
    assert "PRE_REVENUE" in c.flags


def test_persistent_negative_fcf_low_confidence():
    c = classify(sic=7372, latest_revenue=500e6, fcff_history=[-10.0, -20.0, -5.0])
    assert c.dcf_status is DCFStatus.LOW_CONFIDENCE
    assert "PERSISTENT_NEGATIVE_FCF" in c.flags


# --- Comps -----------------------------------------------------------------

def test_summarize_and_imply_pe():
    peers = [
        PeerMetrics(ticker="A", pe=20.0),
        PeerMetrics(ticker="B", pe=30.0),
        PeerMetrics(ticker="C", pe=25.0),
        PeerMetrics(ticker="D", pe=-5.0),  # excluded (non-positive)
    ]
    stat = summarize_multiple(peers, "pe")
    assert stat.n == 3
    assert stat.median == pytest.approx(25.0)
    assert "D" not in stat.peers_used

    target = PeerMetrics(ticker="T", net_income=100.0)
    implied = imply_from_multiple(target, stat, shares_outstanding=50.0)
    # implied equity = 25 * 100 = 2500; per share = 2500/50 = 50
    assert implied.implied_equity_value == pytest.approx(2500.0)
    assert implied.implied_value_per_share == pytest.approx(50.0)


def test_imply_ev_multiple_subtracts_net_debt():
    stat = MultipleStat(multiple="ev_ebitda", n=2, median=10.0, peers_used=["A", "B"])
    target = PeerMetrics(ticker="T", ebitda=200.0, net_debt=300.0)
    implied = imply_from_multiple(target, stat, shares_outstanding=100.0)
    # implied EV = 10*200 = 2000; equity = 2000 - 300 = 1700; per share = 17
    assert implied.implied_equity_value == pytest.approx(1700.0)
    assert implied.implied_value_per_share == pytest.approx(17.0)


def test_run_comps_builds_range():
    peers = [
        PeerMetrics(ticker="A", pe=20.0, pb=4.0),
        PeerMetrics(ticker="B", pe=30.0, pb=6.0),
    ]
    target = PeerMetrics(ticker="T", net_income=100.0, book_equity=400.0)
    res = run_comps(target, peers, shares_outstanding=100.0)
    # P/E median 25 -> equity 2500 -> 25/sh ; P/B median 5 -> equity 2000 -> 20/sh
    pe_share = next(i.implied_value_per_share for i in res.implied_values if i.multiple == "pe")
    pb_share = next(i.implied_value_per_share for i in res.implied_values if i.multiple == "pb")
    assert pe_share == pytest.approx(25.0)
    assert pb_share == pytest.approx(20.0)
    assert res.comps_value_low == pytest.approx(20.0)
    assert res.comps_value_high == pytest.approx(25.0)


def test_build_peer_metrics_excludes_negative_earnings():
    from app.schema.market import BetaResult, MarketData
    from app.schema.normalized import AnnualFinancials
    from app.engine.comps import build_peer_metrics
    from datetime import date

    p = AnnualFinancials(fiscal_year=2024, period_end=date(2024, 12, 31))
    p.income_statement.net_income = -50.0
    p.income_statement.revenue = 1000.0
    p.balance_sheet.total_equity = 800.0
    p.balance_sheet.total_debt = 200.0
    p.balance_sheet.cash_and_equivalents = 100.0
    md = MarketData(ticker="X", price=10.0, shares_outstanding=100.0, market_cap=1000.0,
                    beta=BetaResult(method="x"))
    pm = build_peer_metrics("X", p, md)
    assert pm.pe is None  # negative earnings -> no P/E
    assert any("P/E excluded" in n for n in pm.notes)
    assert pm.pb == pytest.approx(1000.0 / 800.0)


# --- Confidence ------------------------------------------------------------

def test_confidence_high_complete_data():
    res = build_confidence(
        fundamentals_completeness=1.0, years_available=5,
        has_price=True, has_shares=True,
        beta_observations=59, has_beta=True,
        used_placeholder_assumptions=False,
        usable_peers=4, dcf_applicable=True, fcff_positive=True,
        threshold=60,
    )
    assert res.score == 100
    assert res.directional_only is False


def test_confidence_low_triggers_directional():
    res = build_confidence(
        fundamentals_completeness=0.4, years_available=1,
        has_price=False, has_shares=False,
        beta_observations=0, has_beta=False,
        used_placeholder_assumptions=True,
        usable_peers=0, dcf_applicable=True, fcff_positive=False,
        threshold=60,
    )
    assert res.score < 60
    assert res.directional_only is True
    assert any("DIRECTIONAL ONLY" in n for n in res.notes)


def test_confidence_placeholder_penalty():
    common = dict(
        fundamentals_completeness=1.0, years_available=5,
        has_price=True, has_shares=True, beta_observations=59, has_beta=True,
        usable_peers=4, dcf_applicable=True, fcff_positive=True, threshold=60,
    )
    real = build_confidence(used_placeholder_assumptions=False, **common)
    placeholder = build_confidence(used_placeholder_assumptions=True, **common)
    # placeholder costs 0.6 * 10 = 6 points
    assert real.score - placeholder.score == 6
