"""Step 4 tests: Damodaran loader + placeholder generation (isolated temp dir)."""

import importlib

import app.assumptions.damodaran as dmd
from app.config import get_settings


def _reload_with_dir(tmp_path):
    """Point settings at a temp damodaran dir and clear the loader cache."""
    get_settings.cache_clear()
    settings = get_settings()
    object.__setattr__(settings, "damodaran_dir", tmp_path)
    importlib.reload(dmd)
    return dmd


def test_creates_placeholders_when_absent(tmp_path):
    m = _reload_with_dir(tmp_path)
    created = m.ensure_placeholder_files(tmp_path)
    assert all(created.values())
    assert (tmp_path / "unlevered_betas.csv").exists()
    assert (tmp_path / "erp_by_country.csv").exists()
    assert (tmp_path / "tax_by_country.csv").exists()


def test_lookups_flag_placeholder(tmp_path):
    m = _reload_with_dir(tmp_path)
    beta = m.get_unlevered_beta("Computers/Peripherals")
    assert beta.found is True
    assert beta.is_placeholder is True
    assert beta.value > 0

    erp = m.get_equity_risk_premium("United States")
    assert erp.found and erp.value == 0.046

    tax = m.get_marginal_tax_rate("United States")
    assert tax.found and tax.value == 0.25


def test_missing_key_returns_not_found(tmp_path):
    m = _reload_with_dir(tmp_path)
    res = m.get_unlevered_beta("Nonexistent Industry XYZ")
    assert res.found is False
    assert res.value is None


def teardown_module(module):
    # Restore a clean settings singleton for other test modules.
    get_settings.cache_clear()
    importlib.reload(dmd)
