"""Step 3 tests: regression beta math (no network).

Builds price series from known returns so the regression slope (beta) and R^2
are hand-checkable.
"""

import numpy as np
import pandas as pd
import pytest

from app.providers.yfinance_provider import compute_beta


def _prices_from_returns(returns, start=100.0):
    """Convert a return sequence to a date-indexed price level series."""
    idx = pd.date_range("2019-01-31", periods=len(returns) + 1, freq="ME")
    levels = start * np.cumprod(np.concatenate([[1.0], 1.0 + np.asarray(returns)]))
    return pd.Series(levels, index=idx)


def test_beta_exact_linear_slope():
    rng = np.random.default_rng(0)
    market_ret = rng.normal(0.01, 0.04, 60)
    # stock = 1.5x market, exactly -> beta = 1.5, R^2 = 1.0
    stock_ret = 1.5 * market_ret
    res = compute_beta(_prices_from_returns(stock_ret), _prices_from_returns(market_ret))
    assert res.beta == pytest.approx(1.5, rel=1e-6)
    assert res.r_squared == pytest.approx(1.0, rel=1e-9)
    assert res.observations == 60
    assert res.note is None


def test_beta_with_intercept_and_noise_recovers_slope():
    rng = np.random.default_rng(42)
    market_ret = rng.normal(0.008, 0.045, 60)
    noise = rng.normal(0.0, 0.001, 60)  # small idiosyncratic noise
    stock_ret = 0.002 + 0.8 * market_ret + noise  # intercept doesn't bias slope
    res = compute_beta(_prices_from_returns(stock_ret), _prices_from_returns(market_ret))
    assert res.beta == pytest.approx(0.8, abs=0.03)
    assert res.r_squared > 0.95


def test_beta_insufficient_data():
    rng = np.random.default_rng(1)
    market_ret = rng.normal(0.01, 0.04, 10)
    stock_ret = 1.2 * market_ret
    res = compute_beta(_prices_from_returns(stock_ret), _prices_from_returns(market_ret))
    assert res.beta is None
    assert res.observations == 10
    assert "Insufficient" in res.note


def test_beta_empty_series():
    res = compute_beta(pd.Series(dtype="float64"), pd.Series(dtype="float64"))
    assert res.beta is None
    assert res.note is not None
