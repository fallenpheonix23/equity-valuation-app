"""The assembled valuation report and its request/override models.

``ValuationReport`` is the single object returned by ``/valuation`` and consumed
by the export layer. It embeds every sub-result (profile, sector routing,
market data, cost-of-capital, DCF, comps, confidence) so the report is fully
auditable, and a confidence-gated :class:`PriceTarget`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field

from app.assumptions.capm import CostOfEquityResult
from app.assumptions.wacc import CostOfDebtResult, WACCResult
from app.engine.alt_valuation import AltValuationStub
from app.engine.comps import ComparablesResult
from app.engine.confidence import ConfidenceResult
from app.engine.fcff_dcf import DCFResult, FCFFComponents
from app.engine.football_field import FootballFieldResult
from app.engine.projections import ProjectionResult
from app.engine.sector_router import SectorClassification
from app.engine.sensitivity import SensitivityResult
from app.schema.company import CompanyProfile
from app.schema.market import MarketData


class AssumptionOverrides(BaseModel):
    """Optional caller overrides for the POST /valuation endpoint.

    Any field left ``None`` is computed from data. ``operating_margin`` is
    accepted for forward compatibility but not yet wired into the v1 FCFF-growth
    projection (a driver-based model is a TODO); supplying it adds a warning.
    """

    risk_free_rate: Optional[float] = Field(None, description="Decimal, e.g. 0.045.")
    equity_risk_premium: Optional[float] = Field(None, description="Decimal, e.g. 0.046.")
    marginal_tax_rate: Optional[float] = Field(None, description="Decimal, e.g. 0.25.")
    beta: Optional[float] = Field(None, description="Override beta used in CAPM.")
    wacc: Optional[float] = Field(None, description="Override the computed WACC entirely.")
    initial_growth: Optional[float] = Field(None, description="Year-1 FCFF growth (decimal).")
    terminal_growth: Optional[float] = Field(None, description="Perpetuity growth (decimal).")
    projection_years: Optional[int] = Field(None, ge=1, le=15)
    operating_margin: Optional[float] = Field(None, description="Accepted; not yet applied (TODO).")


class ValuationRequest(BaseModel):
    ticker: str
    overrides: Optional[AssumptionOverrides] = None


class AssumptionSet(BaseModel):
    """The cost-of-capital inputs actually used, with sources for auditability."""

    risk_free_rate: float
    risk_free_source: str
    equity_risk_premium: float
    erp_source: str
    country: str = "United States"
    marginal_tax_rate: float
    effective_tax_rate: Optional[float] = None
    tax_source: str
    industry: str
    unlevered_beta: Optional[float] = None
    unlevered_beta_is_placeholder: bool = False
    debt_to_equity: float
    cost_of_equity: CostOfEquityResult
    cost_of_debt: CostOfDebtResult
    wacc: WACCResult
    wacc_used: float = Field(..., description="WACC fed to the DCF (override or computed).")
    used_placeholder_data: bool = False
    notes: list[str] = Field(default_factory=list)


class PriceTarget(BaseModel):
    """Confidence-gated valuation conclusion.

    When ``suppressed`` is True (confidence below threshold), ``value_per_share``
    is ``None`` and only a qualitative ``direction`` is offered.
    """

    suppressed: bool
    value_per_share: Optional[float] = None
    low: Optional[float] = None
    high: Optional[float] = None
    method: str
    market_price: Optional[float] = None
    direction: Optional[str] = Field(None, description="undervalued / overvalued / fairly_valued.")
    upside_pct: Optional[float] = None
    note: Optional[str] = None


class ValuationReport(BaseModel):
    ticker: str
    company_name: Optional[str] = None
    currency: str = "USD"
    as_of: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    report_version: str

    profile: Optional[CompanyProfile] = None
    sector_classification: Optional[SectorClassification] = None
    market: Optional[MarketData] = None

    assumptions: Optional[AssumptionSet] = None

    dcf_status: str = Field("DCF_NOT_RUN", description="DCF applicability/run status.")
    dcf: Optional[DCFResult] = None
    projection: Optional[ProjectionResult] = None
    fcff_components: Optional[FCFFComponents] = None
    alt_valuations: list[AltValuationStub] = Field(default_factory=list)

    comps: Optional[ComparablesResult] = None
    sensitivity: Optional[SensitivityResult] = None
    football_field: Optional[FootballFieldResult] = None
    confidence: Optional[ConfidenceResult] = None
    price_target: Optional[PriceTarget] = None

    overrides: Optional[AssumptionOverrides] = None
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
