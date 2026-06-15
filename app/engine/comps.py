"""Comparable-company analysis — the UNIVERSAL valuation layer.

Runs for every company (unlike DCF). For the target and each peer we compute
trading multiples, then apply the peer-group **median** multiple to the target's
own metric to get an implied value.

Multiples:
* P/E      = market cap / net income
* EV/EBITDA= enterprise value / (EBIT + D&A)
* EV/Sales = enterprise value / revenue
* P/B      = market cap / book equity

EV = market cap + total debt - cash - short-term investments.

Peer selection is a hardcoded registry in v1 (auto-selection is a TODO).
Multiples with non-positive denominators (e.g. negative earnings) are excluded
rather than producing a nonsensical number — never fabricated.

Pure stats (``summarize_multiple``, ``imply_from_multiple``) are separated from
data wiring (``build_peer_metrics``) for unit testing.
"""

from __future__ import annotations

import statistics
from typing import Optional

from pydantic import BaseModel, Field

from app.schema.market import MarketData
from app.schema.normalized import AnnualFinancials

# Hardcoded peer registry (v1). TODO: auto-select peers by SIC/sector + size + liquidity.
PEER_REGISTRY: dict[str, list[str]] = {
    "AAPL": ["MSFT", "GOOGL", "HPQ", "DELL"],
    # India (NSE) — IT services and large-cap examples.
    "INFY.NS": ["TCS.NS", "WIPRO.NS", "HCLTECH.NS", "TECHM.NS"],
    "TCS.NS": ["INFY.NS", "WIPRO.NS", "HCLTECH.NS", "TECHM.NS"],
    "RELIANCE.NS": ["ONGC.NS", "BPCL.NS", "IOC.NS"],
}

MULTIPLES = ("pe", "ev_ebitda", "ev_sales", "pb")
_EV_MULTIPLES = {"ev_ebitda", "ev_sales"}  # imply EV (then subtract net debt)


def peers_for(ticker: str) -> list[str]:
    """Return the hardcoded peer list for a ticker (empty if none registered)."""
    return list(PEER_REGISTRY.get(ticker.upper(), []))


class PeerMetrics(BaseModel):
    """Per-company metrics and trading multiples for the comp set."""

    ticker: str
    price: Optional[float] = None
    market_cap: Optional[float] = None
    enterprise_value: Optional[float] = None
    net_debt: Optional[float] = None

    net_income: Optional[float] = None
    ebitda: Optional[float] = None
    revenue: Optional[float] = None
    book_equity: Optional[float] = None

    pe: Optional[float] = None
    ev_ebitda: Optional[float] = None
    ev_sales: Optional[float] = None
    pb: Optional[float] = None

    notes: list[str] = Field(default_factory=list)


def _net_debt(period: AnnualFinancials) -> Optional[float]:
    bs = period.balance_sheet
    if bs.total_debt is None:
        return None
    return bs.total_debt - (bs.cash_and_equivalents or 0.0) - (bs.short_term_investments or 0.0)


def build_peer_metrics(ticker: str, latest: AnnualFinancials, market: MarketData) -> PeerMetrics:
    """Assemble metrics + multiples from one company's statements and market data.

    A multiple is only set when its denominator is positive; otherwise it stays
    ``None`` with a note (e.g. loss-making company has no meaningful P/E).
    """
    inc, cf, bs = latest.income_statement, latest.cash_flow, latest.balance_sheet
    pm = PeerMetrics(
        ticker=ticker.upper(),
        price=market.price,
        market_cap=market.market_cap,
        net_income=inc.net_income,
        revenue=inc.revenue,
        book_equity=bs.total_equity,
    )

    # EBITDA = EBIT + D&A (prefer cash-flow D&A).
    da = cf.depreciation_amortization
    if da is None:
        da = inc.depreciation_amortization
    if inc.operating_income is not None and da is not None:
        pm.ebitda = inc.operating_income + da

    pm.net_debt = _net_debt(latest)
    if pm.market_cap is not None and pm.net_debt is not None:
        pm.enterprise_value = pm.market_cap + pm.net_debt

    # Multiples (only when denominators are positive).
    if pm.market_cap is not None and pm.net_income and pm.net_income > 0:
        pm.pe = pm.market_cap / pm.net_income
    elif pm.net_income is not None and pm.net_income <= 0:
        pm.notes.append("P/E excluded: non-positive net income.")

    if pm.enterprise_value is not None and pm.ebitda and pm.ebitda > 0:
        pm.ev_ebitda = pm.enterprise_value / pm.ebitda
    if pm.enterprise_value is not None and pm.revenue and pm.revenue > 0:
        pm.ev_sales = pm.enterprise_value / pm.revenue
    if pm.market_cap is not None and pm.book_equity and pm.book_equity > 0:
        pm.pb = pm.market_cap / pm.book_equity
    elif pm.book_equity is not None and pm.book_equity <= 0:
        pm.notes.append("P/B excluded: non-positive book equity.")

    return pm


class MultipleStat(BaseModel):
    multiple: str
    n: int
    median: Optional[float] = None
    mean: Optional[float] = None
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    peers_used: list[str] = Field(default_factory=list)


def summarize_multiple(peers: list[PeerMetrics], multiple: str) -> MultipleStat:
    """Summarize one multiple across peers (ignoring peers lacking that multiple)."""
    pairs = [(p.ticker, getattr(p, multiple)) for p in peers]
    valid = [(t, v) for t, v in pairs if v is not None and v > 0]
    if not valid:
        return MultipleStat(multiple=multiple, n=0)
    values = [v for _, v in valid]
    return MultipleStat(
        multiple=multiple,
        n=len(values),
        median=statistics.median(values),
        mean=statistics.fmean(values),
        minimum=min(values),
        maximum=max(values),
        peers_used=[t for t, _ in valid],
    )


class ImpliedValue(BaseModel):
    multiple: str
    applied_multiple: float = Field(..., description="Peer statistic applied (median by default).")
    basis: str = Field(..., description="Target metric the multiple was applied to.")
    implied_equity_value: Optional[float] = None
    implied_value_per_share: Optional[float] = None
    note: Optional[str] = None


def imply_from_multiple(
    target: PeerMetrics,
    stat: MultipleStat,
    *,
    shares_outstanding: Optional[float],
    use: str = "median",
) -> Optional[ImpliedValue]:
    """Apply a peer multiple statistic to the target's metric -> implied value.

    For EV multiples, implied EV is converted to equity by subtracting the
    target's net debt. Returns ``None`` when the target lacks the basis metric.
    """
    applied = getattr(stat, use)
    if applied is None or stat.n == 0:
        return None

    metric_map = {
        "pe": ("net_income", target.net_income),
        "ev_ebitda": ("ebitda", target.ebitda),
        "ev_sales": ("revenue", target.revenue),
        "pb": ("book_equity", target.book_equity),
    }
    basis, metric = metric_map[stat.multiple]
    if metric is None or metric <= 0:
        return ImpliedValue(
            multiple=stat.multiple, applied_multiple=applied, basis=basis,
            note=f"Target {basis} unavailable/non-positive; cannot apply multiple.",
        )

    if stat.multiple in _EV_MULTIPLES:
        implied_ev = applied * metric
        net_debt = target.net_debt or 0.0
        implied_equity = implied_ev - net_debt
    else:
        implied_equity = applied * metric

    per_share = implied_equity / shares_outstanding if shares_outstanding else None
    return ImpliedValue(
        multiple=stat.multiple,
        applied_multiple=applied,
        basis=basis,
        implied_equity_value=implied_equity,
        implied_value_per_share=per_share,
    )


class ComparablesResult(BaseModel):
    target: str
    peer_selection_method: str = "hardcoded_registry"  # TODO: auto-select
    peers: list[PeerMetrics] = Field(default_factory=list)
    target_metrics: Optional[PeerMetrics] = None
    multiple_stats: dict[str, MultipleStat] = Field(default_factory=dict)
    implied_values: list[ImpliedValue] = Field(default_factory=list)
    comps_value_low: Optional[float] = None
    comps_value_base: Optional[float] = None
    comps_value_high: Optional[float] = None
    notes: list[str] = Field(default_factory=list)


def run_comps(
    target_metrics: PeerMetrics,
    peer_metrics: list[PeerMetrics],
    *,
    shares_outstanding: Optional[float],
) -> ComparablesResult:
    """Full comps pass: per-multiple peer stats + implied target values + range."""
    result = ComparablesResult(target=target_metrics.ticker, target_metrics=target_metrics, peers=peer_metrics)
    if not peer_metrics:
        result.notes.append("No peers available; comps not computed.")
        return result

    per_share_values: list[float] = []
    for multiple in MULTIPLES:
        stat = summarize_multiple(peer_metrics, multiple)
        result.multiple_stats[multiple] = stat
        implied = imply_from_multiple(target_metrics, stat, shares_outstanding=shares_outstanding)
        if implied is not None:
            result.implied_values.append(implied)
            if implied.implied_value_per_share is not None and implied.implied_value_per_share > 0:
                per_share_values.append(implied.implied_value_per_share)

    if per_share_values:
        result.comps_value_low = min(per_share_values)
        result.comps_value_high = max(per_share_values)
        result.comps_value_base = statistics.median(per_share_values)
    else:
        result.notes.append("No implied per-share values (target metrics insufficient).")
    return result
