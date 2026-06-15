"""Step 7 tests: sensitivity grid math + football-field bars (no network)."""

import pytest

from app.engine.comps import MultipleStat, PeerMetrics, run_comps
from app.engine.football_field import build_football_field
from app.engine.sensitivity import centered_axis, generate_sensitivity


# --- axis ------------------------------------------------------------------

def test_centered_axis():
    # base 0.10, delta 0.02, 5 steps -> [0.08, 0.09, 0.10, 0.11, 0.12]
    axis = centered_axis(0.10, 0.02, 5)
    assert axis == pytest.approx([0.08, 0.09, 0.10, 0.11, 0.12])
    assert centered_axis(0.05, 0.01, 1) == [0.05]


# --- sensitivity grid ------------------------------------------------------

def test_grid_center_matches_base_dcf():
    # Same inputs as the step-4 hand-checked DCF: FCFF=[100,110], net_debt=200,
    # shares=100, wacc=0.10, g=0.02 -> value per share 11.4090909.
    res = generate_sensitivity(
        [100.0, 110.0], base_wacc=0.10, base_terminal_growth=0.02,
        net_debt=200.0, shares_outstanding=100.0,
        wacc_delta=0.01, wacc_steps=3, growth_delta=0.005, growth_steps=3,
    )
    assert res.wacc_axis == pytest.approx([0.09, 0.10, 0.11])
    assert res.growth_axis == pytest.approx([0.015, 0.02, 0.025])
    assert res.matrix[1][1] == pytest.approx(11.4090909, rel=1e-5)
    assert res.base_value == pytest.approx(11.4090909, rel=1e-5)


def test_grid_monotonicity():
    res = generate_sensitivity(
        [100.0, 110.0], base_wacc=0.10, base_terminal_growth=0.02,
        net_debt=0.0, shares_outstanding=100.0,
        wacc_delta=0.01, wacc_steps=3, growth_delta=0.005, growth_steps=3,
    )
    # Higher WACC -> lower value (down a column).
    assert res.matrix[0][1] > res.matrix[1][1] > res.matrix[2][1]
    # Higher terminal growth -> higher value (across a row).
    assert res.matrix[1][0] < res.matrix[1][1] < res.matrix[1][2]


def test_grid_invalid_cells_are_none():
    # base wacc 0.03; growth axis reaches up to 0.04 -> some cells g >= wacc.
    res = generate_sensitivity(
        [100.0], base_wacc=0.03, base_terminal_growth=0.03,
        net_debt=0.0, shares_outstanding=10.0,
        wacc_delta=0.01, wacc_steps=3, growth_delta=0.01, growth_steps=3,
    )
    # wacc_axis [0.02,0.03,0.04], growth_axis [0.02,0.03,0.04]
    assert res.matrix[0][0] is None  # g=0.02 >= wacc=0.02
    assert res.matrix[0][2] is None  # g=0.04 >= wacc=0.02
    assert res.matrix[2][0] is not None  # wacc 0.04 > g 0.02 -> valid
    assert any("invalid" in n for n in res.notes)


# --- football field --------------------------------------------------------

def _comps_with_two_peers():
    peers = [
        PeerMetrics(ticker="A", pe=20.0, pb=4.0),
        PeerMetrics(ticker="B", pe=30.0, pb=6.0),
    ]
    target = PeerMetrics(ticker="T", net_income=100.0, book_equity=400.0)
    return run_comps(target, peers, shares_outstanding=100.0)


def test_football_field_bars():
    comps = _comps_with_two_peers()
    ff = build_football_field(
        comps=comps, shares_outstanding=100.0, current_price=22.0,
        dcf_value=18.0, dcf_low=12.0, dcf_high=25.0,
        fifty_two_week_low=15.0, fifty_two_week_high=28.0,
    )
    methods = {b.method for b in ff.bars}
    assert "dcf" in methods
    assert "comps:pe" in methods
    assert "comps:pb" in methods
    assert "trading_range" in methods

    # P/E: peer min 20 / median 25 / max 30 applied to NI 100, /100 shares
    #   -> low 20, base 25, high 30
    pe_bar = next(b for b in ff.bars if b.method == "comps:pe")
    assert (pe_bar.low, pe_bar.base, pe_bar.high) == pytest.approx((20.0, 25.0, 30.0))

    # DCF band low<=base<=high
    dcf_bar = next(b for b in ff.bars if b.method == "dcf")
    assert dcf_bar.low <= dcf_bar.base <= dcf_bar.high == 25.0

    # Trading range uses 52-week low/high with current price as base.
    tr = next(b for b in ff.bars if b.method == "trading_range")
    assert (tr.low, tr.base, tr.high) == pytest.approx((15.0, 22.0, 28.0))

    assert ff.overall_low == pytest.approx(min(b.low for b in ff.bars))
    assert ff.overall_high == pytest.approx(max(b.high for b in ff.bars))


def test_football_field_skips_missing_inputs():
    ff = build_football_field(comps=None, shares_outstanding=None)
    assert ff.bars == []
    assert any("No valuation bars" in n for n in ff.notes)
