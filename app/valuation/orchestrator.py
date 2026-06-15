"""Valuation orchestrator: assemble one :class:`ValuationReport` for a ticker.

Pipeline (each stage is defensive — a failure degrades the report and lowers
confidence rather than crashing):

    fetch (profile, financials, market)
      -> classify sector (DCF applicable?)
      -> cost of capital (CAPM cost of equity, cost of debt, WACC)
      -> DCF  [conditional on sector + FCF]   |  alt-model stubs otherwise
      -> comps [universal]
      -> confidence score
      -> confidence-gated price target

Caller overrides (growth, terminal g, WACC, rf, ERP, tax, beta) are applied
where provided; everything else is computed from data.
"""

from __future__ import annotations

from typing import Optional

from app import __version__
from app.assumptions import damodaran as dmd
from app.assumptions.capm import build_cost_of_equity
from app.assumptions.wacc import build_cost_of_debt, compute_wacc, get_risk_free_rate_tnx
from app.config import get_settings
from app.engine.alt_valuation import ddm_stub, pb_roe_stub, reit_nav_stub
from app.engine.comps import build_peer_metrics, peers_for, run_comps
from app.engine.confidence import build_confidence
from app.engine.fcff_dcf import fcff_from_financials, run_fcff_dcf
from app.engine.football_field import build_football_field
from app.engine.projections import project_fcff
from app.engine.sector_router import DCFStatus, SectorGroup, classify
from app.engine.sensitivity import generate_sensitivity
from app.engine.terminal_value import TerminalGrowthError
from app.providers.base import ProviderError, TickerNotFound
from app.providers.edgar import EdgarProvider
from app.providers.yf_fundamentals import YFinanceFundamentalsProvider
from app.providers.yfinance_provider import YFinanceProvider
from app.valuation.market_resolver import resolve_market
from app.schema.market import BetaResult, MarketData
from app.schema.normalized import NormalizedFinancials
from app.schema.report import (
    AssumptionOverrides,
    AssumptionSet,
    PriceTarget,
    ValuationReport,
)

DEFAULT_RISK_FREE = 0.04
DEFAULT_INITIAL_GROWTH = 0.08
DEFAULT_TERMINAL_GROWTH = 0.025
DEFAULT_PROJECTION_YEARS = 5


def _fcf_proxy_history(fin: NormalizedFinancials) -> list[Optional[float]]:
    """Quick free-cash-flow proxy per year (CFO - CapEx), most recent first.

    Used only for the sector router's persistent-negative-FCF check.
    """
    out: list[Optional[float]] = []
    for p in fin.fiscal_periods:
        cfo = p.cash_flow.operating_cash_flow
        capex = p.cash_flow.capital_expenditures
        out.append(cfo - capex if cfo is not None and capex is not None else None)
    return out


def _revenue_cagr(fin: NormalizedFinancials) -> Optional[float]:
    """Historical revenue CAGR (oldest->latest), clamped to a sane band."""
    revs = [(p.fiscal_year, p.income_statement.revenue) for p in fin.fiscal_periods]
    revs = [(y, r) for y, r in revs if r and r > 0]
    if len(revs) < 2:
        return None
    revs.sort()  # oldest first
    (y0, r0), (yn, rn) = revs[0], revs[-1]
    years = yn - y0
    if years <= 0:
        return None
    cagr = (rn / r0) ** (1.0 / years) - 1.0
    return max(0.0, min(cagr, 0.20))


def build_valuation_report(
    ticker: str,
    overrides: Optional[AssumptionOverrides] = None,
    *,
    edgar: Optional[EdgarProvider] = None,
    yfinance: Optional[YFinanceProvider] = None,
    yf_fundamentals: Optional[YFinanceFundamentalsProvider] = None,
) -> ValuationReport:
    """Build the full report. Raises :class:`TickerNotFound` only for unknown tickers.

    The market/region is inferred from the ticker (e.g. ``.NS``/``.BO`` -> India),
    which selects the fundamentals source (EDGAR vs yfinance), the beta index, the
    currency, and the country used for Damodaran ERP/tax.
    """
    settings = get_settings()
    overrides = overrides or AssumptionOverrides()
    ticker_u = ticker.strip().upper()
    spec = resolve_market(ticker_u)

    # Region-aware provider selection. EDGAR for US; yfinance fundamentals otherwise.
    if spec.uses_edgar:
        fundamentals = edgar or EdgarProvider()
    else:
        fundamentals = yf_fundamentals or YFinanceFundamentalsProvider()
    market_provider = yfinance or YFinanceProvider(market_index=spec.market_index)

    report = ValuationReport(ticker=ticker_u, report_version=__version__,
                             overrides=overrides, currency=spec.currency)
    if overrides.operating_margin is not None:
        report.warnings.append(
            "operating_margin override accepted but not yet applied (v1 uses an "
            "FCFF-growth projection; driver-based margins are a TODO)."
        )

    if spec.region != "US" and spec.note:
        report.warnings.append(spec.note)

    # --- 1. Fetch (profile, financials, market) ---------------------------
    try:
        report.profile = fundamentals.get_company_profile(ticker_u)
        report.company_name = report.profile.name
    except TickerNotFound:
        raise  # the route turns this into a 404
    except ProviderError as exc:
        report.errors.append(f"Company profile unavailable: {exc}")

    fin: Optional[NormalizedFinancials] = None
    try:
        fin = fundamentals.get_financials(ticker_u)
        report.currency = fin.currency or spec.currency
        if report.company_name is None:
            report.company_name = fin.company_name
    except TickerNotFound:
        raise
    except ProviderError as exc:
        report.errors.append(f"Financials unavailable: {exc}")

    market: MarketData = None  # type: ignore[assignment]
    try:
        market = market_provider.get_market_data(ticker_u)
    except Exception as exc:  # provider is already defensive, but be safe
        report.errors.append(f"Market data unavailable: {exc}")
        market = MarketData(ticker=ticker_u, beta=BetaResult(method="unavailable", note=str(exc)))
    report.market = market

    sic = report.profile.sic if report.profile else None
    sic_desc = report.profile.sic_description if report.profile else None
    sector_hint = report.profile.sector if report.profile else None
    industry_hint = report.profile.industry if report.profile else None

    # --- 2. Sector routing ------------------------------------------------
    latest_rev = fin.latest.income_statement.revenue if (fin and fin.latest) else None
    fcf_hist = _fcf_proxy_history(fin) if fin else None
    classification = classify(
        sic=sic, sic_description=sic_desc, sector_hint=sector_hint, industry_hint=industry_hint,
        latest_revenue=latest_rev, fcff_history=fcf_hist,
    )
    report.sector_classification = classification

    # --- 3. Cost of capital ----------------------------------------------
    used_placeholder = False
    if fin and fin.latest and market is not None:
        bs = fin.latest.balance_sheet
        inc = fin.latest.income_statement

        rf = overrides.risk_free_rate
        rf_source = "override"
        if rf is None:
            if spec.default_risk_free is not None:
                # Non-US region with no live source wired in (e.g. India 10Y proxy).
                rf, rf_source = spec.default_risk_free, spec.risk_free_label
                report.warnings.append(
                    f"Risk-free rate uses a default proxy ({spec.risk_free_label}); "
                    "override with --rf / the API for precision."
                )
            else:
                rf = get_risk_free_rate_tnx()
                rf_source = "yfinance ^TNX"
                if rf is None:
                    rf, rf_source = DEFAULT_RISK_FREE, "default fallback"
                    report.warnings.append("Risk-free rate unavailable; used default 4%.")

        erp_lk = dmd.get_equity_risk_premium(spec.country)
        erp = overrides.equity_risk_premium if overrides.equity_risk_premium is not None else erp_lk.value
        erp_source = "override" if overrides.equity_risk_premium is not None else f"Damodaran ({spec.country})"
        used_placeholder = used_placeholder or erp_lk.is_placeholder

        tax_lk = dmd.get_marginal_tax_rate(spec.country)
        marginal_tax = overrides.marginal_tax_rate if overrides.marginal_tax_rate is not None else tax_lk.value
        tax_source = "override" if overrides.marginal_tax_rate is not None else f"Damodaran ({spec.country})"
        used_placeholder = used_placeholder or tax_lk.is_placeholder

        if erp is None:
            erp, erp_source = 0.05, f"default (no ERP for {spec.country})"
            report.warnings.append(f"No ERP for {spec.country}; used 5% default.")
        if marginal_tax is None:
            marginal_tax, tax_source = 0.25, f"default (no tax for {spec.country})"
            report.warnings.append(f"No marginal tax for {spec.country}; used 25% default.")

        effective_tax = None
        if inc.income_tax_expense is not None and inc.pretax_income and inc.pretax_income > 0:
            effective_tax = inc.income_tax_expense / inc.pretax_income

        # Industry beta: SIC-mapped for US; "Total Market" elsewhere (no SIC).
        industry = dmd.industry_for_sic(sic) if spec.uses_edgar else "Total Market"
        ubeta_lk = dmd.get_unlevered_beta(industry)
        used_placeholder = used_placeholder or ubeta_lk.is_placeholder

        mcap = market.market_cap or 0.0
        total_debt = bs.total_debt or 0.0
        # Equity weight for WACC: market cap when available, else book equity
        # (some BSE codes lack shares on yfinance, so market cap is unknown).
        equity_for_weight = mcap
        if equity_for_weight <= 0 and bs.total_equity and bs.total_equity > 0:
            equity_for_weight = bs.total_equity
            report.warnings.append(
                "Market cap unavailable; used book equity for WACC weighting (less precise)."
            )
        de = total_debt / equity_for_weight if equity_for_weight > 0 else 0.0

        # Beta override is treated as a regression-style beta (used directly).
        regression_beta = overrides.beta if overrides.beta is not None else market.beta.beta
        prefer = "regression" if overrides.beta is not None else "bottom_up"
        coe = build_cost_of_equity(
            risk_free_rate=rf, equity_risk_premium=erp, marginal_tax_rate=marginal_tax,
            debt_to_equity=de, unlevered_beta=ubeta_lk.value,
            regression_beta=regression_beta, prefer=prefer,
        )
        cod = build_cost_of_debt(
            interest_expense=inc.interest_expense, total_debt=bs.total_debt,
            ebit=inc.operating_income, tax_rate=marginal_tax, risk_free_rate=rf,
        )
        wacc = compute_wacc(
            cost_of_equity=coe.cost_of_equity or 0.0,
            after_tax_cost_of_debt=cod.after_tax_cost_of_debt or 0.0,
            equity_value=equity_for_weight, debt_value=total_debt,
        )
        wacc_used = overrides.wacc if overrides.wacc is not None else (wacc.wacc or 0.0)

        report.assumptions = AssumptionSet(
            risk_free_rate=rf, risk_free_source=rf_source,
            equity_risk_premium=erp, erp_source=erp_source, country=spec.country,
            marginal_tax_rate=marginal_tax, effective_tax_rate=effective_tax, tax_source=tax_source,
            industry=industry, unlevered_beta=ubeta_lk.value,
            unlevered_beta_is_placeholder=ubeta_lk.is_placeholder,
            debt_to_equity=de, cost_of_equity=coe, cost_of_debt=cod, wacc=wacc,
            wacc_used=wacc_used, used_placeholder_data=used_placeholder,
            notes=(["Cost-of-capital inputs use PLACEHOLDER Damodaran data."] if used_placeholder else []),
        )
    else:
        report.warnings.append("Insufficient data for cost-of-capital; skipped WACC/DCF.")

    # --- 4. DCF (conditional) or alternative-model stubs ------------------
    dcf_per_share: Optional[float] = None
    fcff_positive: Optional[bool] = None

    if not classification.dcf_applicable:
        report.dcf_status = DCFStatus.NOT_APPLICABLE.value
        echo = {"sic": sic, "reason": classification.reason}
        if classification.sector_group is SectorGroup.REIT:
            report.alt_valuations.append(reit_nav_stub(**echo))
        else:
            report.alt_valuations.extend([ddm_stub(**echo), pb_roe_stub(**echo)])
    elif report.assumptions is not None and fin is not None and fin.latest is not None:
        prior = fin.fiscal_periods[1] if len(fin.fiscal_periods) > 1 else None
        tax_for_fcff = report.assumptions.effective_tax_rate or report.assumptions.marginal_tax_rate
        fcff = fcff_from_financials(fin.latest, prior, tax_rate=tax_for_fcff)
        report.fcff_components = fcff

        if fcff.fcff is None:
            report.dcf_status = "DCF_SKIPPED_MISSING_FCFF"
            report.warnings.append("FCFF not computable (missing drivers); DCF skipped.")
        else:
            fcff_positive = fcff.fcff > 0
            init_g = overrides.initial_growth
            if init_g is None:
                init_g = _revenue_cagr(fin) or DEFAULT_INITIAL_GROWTH
            term_g = overrides.terminal_growth if overrides.terminal_growth is not None else DEFAULT_TERMINAL_GROWTH
            years = overrides.projection_years or DEFAULT_PROJECTION_YEARS
            wacc_used = report.assumptions.wacc_used

            proj = project_fcff(fcff.fcff, years=years, initial_growth=init_g, terminal_growth=term_g)
            report.projection = proj
            net_debt = (fin.latest.balance_sheet.total_debt or 0.0) \
                - (fin.latest.balance_sheet.cash_and_equivalents or 0.0) \
                - (fin.latest.balance_sheet.short_term_investments or 0.0)
            try:
                dcf = run_fcff_dcf(
                    proj.projected_fcff, wacc=wacc_used, terminal_growth=term_g,
                    net_debt=net_debt, shares_outstanding=market.shares_outstanding,
                )
                report.dcf = dcf
                dcf_per_share = dcf.value_per_share
                report.dcf_status = (
                    DCFStatus.LOW_CONFIDENCE.value
                    if classification.dcf_status is DCFStatus.LOW_CONFIDENCE
                    else DCFStatus.APPLICABLE.value
                )
                # Sensitivity grid: WACC x terminal growth around the base case.
                report.sensitivity = generate_sensitivity(
                    proj.projected_fcff,
                    base_wacc=wacc_used, base_terminal_growth=term_g,
                    net_debt=net_debt, shares_outstanding=market.shares_outstanding,
                )
            except (TerminalGrowthError, ValueError) as exc:
                report.dcf_status = "DCF_ERROR"
                report.errors.append(f"DCF failed: {exc}")
    else:
        report.dcf_status = "DCF_SKIPPED_NO_ASSUMPTIONS"

    # --- 5. Comps (universal) --------------------------------------------
    comps_base: Optional[float] = None
    usable_peers = 0
    if fin is not None and fin.latest is not None and market is not None:
        target_pm = build_peer_metrics(ticker_u, fin.latest, market)
        peer_pms = []
        for pt in peers_for(ticker_u):
            try:
                # Peers share the target's region, so use the resolved providers.
                pf = fundamentals.get_financials(pt)
                pmd = market_provider.get_market_data(pt)
                if pf.latest is not None:
                    peer_pms.append(build_peer_metrics(pt, pf.latest, pmd))
            except Exception as exc:
                report.warnings.append(f"Peer {pt} skipped: {exc}")
        comps = run_comps(target_pm, peer_pms, shares_outstanding=market.shares_outstanding)
        report.comps = comps
        comps_base = comps.comps_value_base
        if not peer_pms:
            report.warnings.append(
                "No peers available for comps (auto-peer-selection is a TODO)."
            )
        usable_peers = comps.multiple_stats.get("pe").n if comps.multiple_stats.get("pe") else 0
    else:
        report.warnings.append("Insufficient data for comps.")

    # --- 5b. Football field (DCF band + comp multiples + 52-week range) ---
    dcf_low = dcf_high = None
    if report.sensitivity is not None:
        valid = [c for row in report.sensitivity.matrix for c in row if c is not None and c > 0]
        if valid:
            dcf_low, dcf_high = min(valid), max(valid)
    report.football_field = build_football_field(
        comps=report.comps,
        shares_outstanding=market.shares_outstanding if market else None,
        current_price=market.price if market else None,
        dcf_value=dcf_per_share, dcf_low=dcf_low, dcf_high=dcf_high,
        fifty_two_week_low=market.fifty_two_week_low if market else None,
        fifty_two_week_high=market.fifty_two_week_high if market else None,
    )

    # --- 6. Confidence ----------------------------------------------------
    completeness = fin.latest.completeness if (fin and fin.latest) else 0.0
    years_available = len(fin.fiscal_periods) if fin else 0
    conf = build_confidence(
        fundamentals_completeness=completeness,
        years_available=years_available,
        has_price=market.price is not None if market else False,
        has_shares=market.shares_outstanding is not None if market else False,
        beta_observations=market.beta.observations if market else 0,
        has_beta=market.beta.beta is not None if market else False,
        used_placeholder_assumptions=used_placeholder,
        usable_peers=usable_peers,
        dcf_applicable=classification.dcf_applicable,
        dcf_low_confidence=classification.dcf_status is DCFStatus.LOW_CONFIDENCE,
        fcff_positive=fcff_positive,
        threshold=settings.confidence_threshold,
    )
    report.confidence = conf

    # --- 7. Confidence-gated price target --------------------------------
    report.price_target = _build_price_target(
        dcf_per_share=dcf_per_share,
        comps_low=report.comps.comps_value_low if report.comps else None,
        comps_base=comps_base,
        comps_high=report.comps.comps_value_high if report.comps else None,
        market_price=market.price if market else None,
        directional_only=conf.directional_only,
        dcf_applicable=classification.dcf_applicable,
    )
    return report


def _build_price_target(
    *,
    dcf_per_share: Optional[float],
    comps_low: Optional[float],
    comps_base: Optional[float],
    comps_high: Optional[float],
    market_price: Optional[float],
    directional_only: bool,
    dcf_applicable: bool,
) -> PriceTarget:
    """Blend DCF + comps into a gated price target (suppressed if low confidence)."""
    candidates = [v for v in (dcf_per_share, comps_base) if v is not None and v > 0]
    lows = [v for v in (dcf_per_share, comps_low) if v is not None and v > 0]
    highs = [v for v in (dcf_per_share, comps_high) if v is not None and v > 0]

    method_parts = []
    if dcf_per_share is not None and dcf_applicable:
        method_parts.append("DCF")
    if comps_base is not None:
        method_parts.append("comps median")
    method = " + ".join(method_parts) if method_parts else "none"

    if not candidates:
        return PriceTarget(
            suppressed=True, method=method, market_price=market_price,
            note="No usable valuation outputs; cannot form a price target.",
        )

    point = sum(candidates) / len(candidates)
    low = min(lows) if lows else min(candidates)
    high = max(highs) if highs else max(candidates)

    direction = upside = None
    if market_price and market_price > 0:
        upside = point / market_price - 1.0
        if point > market_price * 1.10:
            direction = "undervalued"
        elif point < market_price * 0.90:
            direction = "overvalued"
        else:
            direction = "fairly_valued"

    if directional_only:
        return PriceTarget(
            suppressed=True, value_per_share=None, low=None, high=None,
            method=method, market_price=market_price, direction=direction,
            note="Confidence below threshold: precise target suppressed (directional only).",
        )
    return PriceTarget(
        suppressed=False, value_per_share=point, low=low, high=high,
        method=f"blended ({method})", market_price=market_price,
        direction=direction, upside_pct=upside,
    )
