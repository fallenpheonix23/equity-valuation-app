"""CLI rendering tests (no network) using the shared sample_report fixture."""

from app.cli import _overrides_from_args, render_report


def test_render_report_has_all_sections(sample_report):
    text = render_report(sample_report)
    for heading in [
        "MARKET SNAPSHOT",
        "COST-OF-CAPITAL ASSUMPTIONS",
        "DISCOUNTED CASH FLOW",
        "COMPARABLE COMPANIES",
        "SENSITIVITY",
        "FOOTBALL FIELD",
        "CONFIDENCE",
        "PRICE TARGET",
    ]:
        assert heading in text
    assert sample_report.ticker in text


def test_render_report_is_string(sample_report):
    assert isinstance(render_report(sample_report), str)
    assert len(render_report(sample_report)) > 200


def test_overrides_from_args():
    import argparse

    ns = argparse.Namespace(
        rf=0.04, erp=None, tax=None, beta=None, wacc=0.08,
        initial_growth=0.12, terminal_growth=None, years=None,
    )
    ov = _overrides_from_args(ns)
    assert ov.risk_free_rate == 0.04
    assert ov.wacc == 0.08
    assert ov.initial_growth == 0.12
    assert ov.equity_risk_premium is None


def test_overrides_none_when_empty():
    import argparse

    ns = argparse.Namespace(
        rf=None, erp=None, tax=None, beta=None, wacc=None,
        initial_growth=None, terminal_growth=None, years=None,
    )
    assert _overrides_from_args(ns) is None
