"""Normalized, currency-aware financial schema.

This is the single contract that every ``DataProvider`` produces and every
engine module consumes. Design rules baked in here:

* **Never fabricate.** Every monetary line item is ``Optional[float]``. An
  absent value is ``None`` (and recorded in :attr:`AnnualFinancials.missing`),
  never silently coerced to ``0``. Downstream confidence scoring reads the
  missing list directly.
* **Currency- and unit-aware.** Values are stored in absolute units of the
  stated :attr:`NormalizedFinancials.currency` (e.g. whole US dollars, not
  thousands). Share counts are absolute share units.
* **Provenance.** For each populated field we record which source concept
  (e.g. a us-gaap XBRL tag) it came from, so the report is auditable.

Statements are modeled per fiscal year so later steps can compute changes in
working capital, multi-year growth, and projection bases.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Canonical line-item catalog
# ---------------------------------------------------------------------------
# (statement_attr, field_attr) pairs that define "the data we want for every
# company." Used to compute the per-period ``missing`` list. Keeping this as an
# explicit catalog (rather than introspecting the models) lets us mark a field
# as "expected" for completeness scoring even when no provider supplies it.
CANONICAL_FIELDS: tuple[tuple[str, str], ...] = (
    ("income_statement", "revenue"),
    ("income_statement", "cost_of_revenue"),
    ("income_statement", "gross_profit"),
    ("income_statement", "operating_income"),
    ("income_statement", "interest_expense"),
    ("income_statement", "pretax_income"),
    ("income_statement", "income_tax_expense"),
    ("income_statement", "net_income"),
    ("income_statement", "depreciation_amortization"),
    ("balance_sheet", "cash_and_equivalents"),
    ("balance_sheet", "short_term_investments"),
    ("balance_sheet", "total_current_assets"),
    ("balance_sheet", "total_current_liabilities"),
    ("balance_sheet", "short_term_debt"),
    ("balance_sheet", "long_term_debt"),
    ("balance_sheet", "total_debt"),
    ("balance_sheet", "total_equity"),
    ("balance_sheet", "total_assets"),
    ("cash_flow", "operating_cash_flow"),
    ("cash_flow", "capital_expenditures"),
    ("cash_flow", "depreciation_amortization"),
    ("cash_flow", "dividends_paid"),
)


class IncomeStatement(BaseModel):
    """Annual income-statement line items, in reporting currency (absolute)."""

    revenue: Optional[float] = Field(None, description="Total revenue / net sales.")
    cost_of_revenue: Optional[float] = Field(None, description="Cost of goods/services sold.")
    gross_profit: Optional[float] = Field(None, description="Revenue - cost of revenue.")
    operating_income: Optional[float] = Field(None, description="Operating income (EBIT).")
    interest_expense: Optional[float] = Field(None, description="Interest expense (cost of debt input).")
    pretax_income: Optional[float] = Field(None, description="Income before income taxes.")
    income_tax_expense: Optional[float] = Field(None, description="Income tax provision (for effective rate).")
    net_income: Optional[float] = Field(None, description="Net income attributable to the company.")
    depreciation_amortization: Optional[float] = Field(
        None, description="D&A as reported on the income statement, if separately stated."
    )


class BalanceSheet(BaseModel):
    """Annual balance-sheet line items (point-in-time at period end)."""

    cash_and_equivalents: Optional[float] = Field(None, description="Cash and cash equivalents.")
    short_term_investments: Optional[float] = Field(None, description="Current marketable securities.")
    total_current_assets: Optional[float] = Field(None, description="Total current assets (working-capital input).")
    total_current_liabilities: Optional[float] = Field(None, description="Total current liabilities (working-capital input).")
    short_term_debt: Optional[float] = Field(None, description="Current portion of debt / short-term borrowings.")
    long_term_debt: Optional[float] = Field(None, description="Long-term debt (non-current).")
    total_debt: Optional[float] = Field(None, description="Total interest-bearing debt (direct or short+long).")
    total_equity: Optional[float] = Field(None, description="Total stockholders' equity.")
    total_assets: Optional[float] = Field(None, description="Total assets.")


class CashFlow(BaseModel):
    """Annual cash-flow line items, in reporting currency (absolute)."""

    operating_cash_flow: Optional[float] = Field(None, description="Net cash from operating activities (CFO).")
    capital_expenditures: Optional[float] = Field(
        None, description="Capital expenditures. Stored as a POSITIVE outflow magnitude."
    )
    depreciation_amortization: Optional[float] = Field(
        None, description="D&A from the cash-flow statement (preferred D&A source for FCFF)."
    )
    dividends_paid: Optional[float] = Field(
        None, description="Common dividends paid. Stored as a POSITIVE outflow magnitude."
    )


class AnnualFinancials(BaseModel):
    """All three statements for a single fiscal year, plus provenance."""

    fiscal_year: int = Field(..., description="Fiscal year label (the 'fy' from the filing).")
    period_end: date = Field(..., description="Fiscal period end date.")
    income_statement: IncomeStatement = Field(default_factory=IncomeStatement)
    balance_sheet: BalanceSheet = Field(default_factory=BalanceSheet)
    cash_flow: CashFlow = Field(default_factory=CashFlow)

    # "{statement}.{field}" -> source concept tag (e.g. a us-gaap XBRL name).
    provenance: dict[str, str] = Field(default_factory=dict)
    # Canonical "{statement}.{field}" paths with no value for this period.
    missing: list[str] = Field(default_factory=list)

    def compute_missing(self) -> list[str]:
        """Recompute and store the list of canonical fields absent this period."""
        missing: list[str] = []
        for stmt_attr, field_attr in CANONICAL_FIELDS:
            stmt = getattr(self, stmt_attr)
            if getattr(stmt, field_attr) is None:
                missing.append(f"{stmt_attr}.{field_attr}")
        self.missing = missing
        return missing

    @property
    def completeness(self) -> float:
        """Fraction (0-1) of canonical fields populated for this period."""
        total = len(CANONICAL_FIELDS)
        return (total - len(self.missing)) / total if total else 0.0


class NormalizedFinancials(BaseModel):
    """Provider-agnostic financial dataset for one company.

    Consumed by the whole valuation engine. ``fiscal_periods`` is ordered most
    recent first; :attr:`latest` is the basis year for valuation.
    """

    ticker: str
    cik: Optional[str] = Field(None, description="SEC CIK (zero-padded), when sourced from EDGAR.")
    company_name: Optional[str] = None
    currency: str = Field("USD", description="Reporting currency of all monetary values.")
    unit_scale: str = Field("absolute", description="Values are in absolute units (not thousands/millions).")
    source: str = Field(..., description="Originating provider, e.g. 'EDGAR'.")

    fiscal_periods: list[AnnualFinancials] = Field(
        default_factory=list, description="Annual statements, most recent first."
    )
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def latest(self) -> Optional[AnnualFinancials]:
        """Most recent fiscal year, or None if no periods were parsed."""
        return self.fiscal_periods[0] if self.fiscal_periods else None

    @property
    def fiscal_years(self) -> list[int]:
        return [p.fiscal_year for p in self.fiscal_periods]
