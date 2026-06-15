"""Step 4 tests: WACC + FCFF DCF + terminal value with hand-checked numbers.

All inputs are fixed constants (no live data) so every expected value is
computed by hand in the comments.
"""

import pytest

from app.assumptions.capm import (
    build_cost_of_equity,
    capm_cost_of_equity,
    relever_beta,
)
from app.assumptions.wacc import (
    build_cost_of_debt,
    compute_wacc,
    synthetic_spread_from_coverage,
)
from app.engine.fcff_dcf import compute_fcff, run_fcff_dcf
from app.engine.terminal_value import (
    TerminalGrowthError,
    gordon_growth_terminal_value,
)


# --- CAPM ------------------------------------------------------------------

def test_relever_beta():
    # 1.0 * (1 + (1-0.25)*0.5) = 1.0 * 1.375 = 1.375
    assert relever_beta(1.0, debt_to_equity=0.5, tax_rate=0.25) == pytest.approx(1.375)


def test_capm_cost_of_equity():
    # 0.04 + 1.1 * 0.05 = 0.095
    assert capm_cost_of_equity(0.04, 1.1, 0.05) == pytest.approx(0.095)


def test_build_cost_of_equity_prefers_bottom_up():
    # unlevered 1.0, D/E 0.5, tax 0.25 -> levered 1.375
    # coe = 0.04 + 1.375*0.05 = 0.108750
    res = build_cost_of_equity(
        risk_free_rate=0.04,
        equity_risk_premium=0.05,
        marginal_tax_rate=0.25,
        debt_to_equity=0.5,
        unlevered_beta=1.0,
        regression_beta=1.2,
    )
    assert res.beta_source == "bottom_up_relevered"
    assert res.levered_beta_bottom_up == pytest.approx(1.375)
    assert res.cost_of_equity == pytest.approx(0.108750)
    # regression alternative reported alongside: 0.04 + 1.2*0.05 = 0.10
    assert res.cost_of_equity_regression == pytest.approx(0.10)


def test_build_cost_of_equity_falls_back_to_regression():
    res = build_cost_of_equity(
        risk_free_rate=0.04,
        equity_risk_premium=0.05,
        marginal_tax_rate=0.25,
        debt_to_equity=0.5,
        unlevered_beta=None,
        regression_beta=1.2,
    )
    assert res.beta_source == "regression"
    assert res.cost_of_equity == pytest.approx(0.10)
    assert any("fell back" in n for n in res.notes)


# --- Cost of debt ----------------------------------------------------------

def test_cost_of_debt_effective():
    # interest 100 / debt 2000 = 0.05 pretax; after-tax 0.05*(1-0.25)=0.0375
    res = build_cost_of_debt(
        interest_expense=100.0, total_debt=2000.0, ebit=500.0,
        tax_rate=0.25, risk_free_rate=0.04,
    )
    assert res.method.startswith("effective")
    assert res.pre_tax_cost_of_debt == pytest.approx(0.05)
    assert res.after_tax_cost_of_debt == pytest.approx(0.0375)


def test_cost_of_debt_default_spread_when_no_interest():
    # AAPL-like: no interest expense -> rf + default spread
    res = build_cost_of_debt(
        interest_expense=None, total_debt=90000.0, ebit=120000.0,
        tax_rate=0.25, risk_free_rate=0.04, default_spread=0.0118,
    )
    assert res.method == "default_spread_proxy"
    assert res.pre_tax_cost_of_debt == pytest.approx(0.0518)


def test_synthetic_spread_buckets():
    assert synthetic_spread_from_coverage(10.0) == pytest.approx(0.0069)  # AAA bucket
    assert synthetic_spread_from_coverage(3.0) == pytest.approx(0.0133)   # BBB bucket
    assert synthetic_spread_from_coverage(0.1) == pytest.approx(0.1512)   # D bucket


# --- WACC ------------------------------------------------------------------

def test_compute_wacc():
    # E=8000, D=2000 -> w_e=0.8, w_d=0.2
    # wacc = 0.8*0.095 + 0.2*0.0375 = 0.076 + 0.0075 = 0.0835
    res = compute_wacc(
        cost_of_equity=0.095,
        after_tax_cost_of_debt=0.0375,
        equity_value=8000.0,
        debt_value=2000.0,
    )
    assert res.weight_equity == pytest.approx(0.8)
    assert res.weight_debt == pytest.approx(0.2)
    assert res.wacc == pytest.approx(0.0835)


# --- Terminal value --------------------------------------------------------

def test_gordon_terminal_value():
    # fcff_last=100, wacc=0.10, g=0.02
    # fcff_next = 102; tv = 102 / 0.08 = 1275
    res = gordon_growth_terminal_value(100.0, 0.10, 0.02)
    assert res.fcff_terminal == pytest.approx(102.0)
    assert res.terminal_value == pytest.approx(1275.0)


def test_gordon_rejects_g_ge_wacc():
    with pytest.raises(TerminalGrowthError):
        gordon_growth_terminal_value(100.0, 0.05, 0.05)
    with pytest.raises(TerminalGrowthError):
        gordon_growth_terminal_value(100.0, 0.05, 0.06)


# --- FCFF + full DCF -------------------------------------------------------

def test_compute_fcff():
    # nopat = 500*(1-0.25)=375; +100 -120 -30 = 325
    fcff = compute_fcff(ebit=500.0, tax_rate=0.25, dep_amort=100.0, capex=120.0, delta_nwc=30.0)
    assert fcff == pytest.approx(325.0)


def test_run_fcff_dcf_hand_checked():
    # FCFF=[100,110], wacc=0.10, g=0.02, net_debt=200, shares=100
    #   df1=1/1.1=0.909091, df2=1/1.21=0.826446
    #   pv1=90.90909, pv2=90.90909 -> pv_explicit=181.81818
    #   tv = 110*1.02/0.08 = 112.2/0.08 = 1402.5
    #   pv_tv = 1402.5/1.21 = 1159.09091
    #   EV = 181.81818 + 1159.09091 = 1340.90909
    #   equity = 1340.90909 - 200 = 1140.90909 ; per_share = 11.4090909
    res = run_fcff_dcf([100.0, 110.0], wacc=0.10, terminal_growth=0.02,
                       net_debt=200.0, shares_outstanding=100.0)
    assert res.pv_explicit_fcff == pytest.approx(181.81818, rel=1e-5)
    assert res.terminal_value == pytest.approx(1402.5)
    assert res.pv_terminal_value == pytest.approx(1159.09091, rel=1e-5)
    assert res.enterprise_value == pytest.approx(1340.90909, rel=1e-5)
    assert res.equity_value == pytest.approx(1140.90909, rel=1e-5)
    assert res.value_per_share == pytest.approx(11.4090909, rel=1e-5)
    assert res.terminal_value_pct_of_ev == pytest.approx(1159.09091 / 1340.90909, rel=1e-5)


def test_run_fcff_dcf_validates_inputs():
    with pytest.raises(ValueError):
        run_fcff_dcf([], wacc=0.1, terminal_growth=0.02)
    with pytest.raises(ValueError):
        run_fcff_dcf([100.0], wacc=0.0, terminal_growth=0.02)
