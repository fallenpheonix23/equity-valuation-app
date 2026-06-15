"""Company profile / classification metadata (from EDGAR submissions API).

Carries the SIC code used by the sector router. Kept separate from financial
statements; like the rest of the schema, unknown fields are ``None`` rather than
guessed.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class CompanyProfile(BaseModel):
    ticker: str
    cik: Optional[str] = None
    name: Optional[str] = None
    sic: Optional[int] = Field(None, description="Standard Industrial Classification code (US/EDGAR only).")
    sic_description: Optional[str] = None
    sector: Optional[str] = Field(None, description="Sector label (used when SIC is unavailable, e.g. non-US).")
    industry: Optional[str] = Field(None, description="Industry label (used when SIC is unavailable).")
    exchange: Optional[str] = None
    fiscal_year_end: Optional[str] = Field(None, description="MMDD fiscal year end, if reported.")
    source: str = "EDGAR"
