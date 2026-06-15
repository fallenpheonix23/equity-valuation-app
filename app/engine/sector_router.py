"""Sector routing: decide whether a standard FCFF DCF applies.

Classification uses the SIC code (from EDGAR). Per the design brief:

* **Banks / depository institutions, insurers, and REITs** do NOT get a standard
  FCFF DCF — capital structure is the business, so unlevered FCFF is
  meaningless. We return ``DCF_NOT_APPLICABLE`` with a reason and a recommended
  alternative (DDM / P-B-vs-ROE / NAV-P-FFO), relying on comps as the universal
  layer.
* **Pre-revenue or persistently negative-FCF** companies still get a DCF, but it
  is flagged low-confidence.

Comps run for everyone regardless of this routing.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional, Sequence

from pydantic import BaseModel, Field


class SectorGroup(str, Enum):
    BANK = "bank"
    INSURANCE = "insurance"
    REIT = "reit"
    STANDARD = "standard"
    UNKNOWN = "unknown"


class DCFStatus(str, Enum):
    APPLICABLE = "DCF_APPLICABLE"
    NOT_APPLICABLE = "DCF_NOT_APPLICABLE"
    LOW_CONFIDENCE = "DCF_LOW_CONFIDENCE"


# SIC ranges (inclusive) -> sector group. Order matters; first match wins.
_SIC_RULES: list[tuple[int, int, SectorGroup]] = [
    (6798, 6798, SectorGroup.REIT),          # Real Estate Investment Trusts
    (6000, 6199, SectorGroup.BANK),          # Depository & non-depository credit
    (6300, 6411, SectorGroup.INSURANCE),     # Insurance carriers / agents
]

_ALT_METHOD = {
    SectorGroup.BANK: "DDM or P/B-vs-ROE (excess return)",
    SectorGroup.INSURANCE: "DDM or P/B-vs-ROE (excess return)",
    SectorGroup.REIT: "NAV / P-FFO (or DDM)",
}


class SectorClassification(BaseModel):
    sic: Optional[int] = None
    sic_description: Optional[str] = None
    sector_group: SectorGroup
    dcf_applicable: bool
    dcf_status: DCFStatus
    reason: str
    recommended_alt_method: Optional[str] = None
    flags: list[str] = Field(default_factory=list)


def classify_sic(sic: Optional[int]) -> SectorGroup:
    """Map a SIC code to a sector group (no FCFF for bank/insurance/reit)."""
    if sic is None:
        return SectorGroup.UNKNOWN
    for lo, hi, group in _SIC_RULES:
        if lo <= sic <= hi:
            return group
    return SectorGroup.STANDARD


def classify_text(*hints: Optional[str]) -> SectorGroup:
    """Classify by sector/industry text (used when SIC is unavailable, e.g. non-US).

    Returns STANDARD when text is present but matches no special bucket, and
    UNKNOWN when there is no usable text at all.
    """
    text = " ".join(h for h in hints if h).lower()
    if not text.strip():
        return SectorGroup.UNKNOWN
    if "reit" in text or "real estate investment" in text:
        return SectorGroup.REIT
    if "insurance" in text:
        return SectorGroup.INSURANCE
    if "bank" in text:
        return SectorGroup.BANK
    return SectorGroup.STANDARD


def classify(
    *,
    sic: Optional[int],
    sic_description: Optional[str] = None,
    sector_hint: Optional[str] = None,
    industry_hint: Optional[str] = None,
    latest_revenue: Optional[float] = None,
    fcff_history: Optional[Sequence[Optional[float]]] = None,
) -> SectorClassification:
    """Classify a company and decide DCF applicability.

    Uses the SIC code when available; otherwise falls back to sector/industry
    text hints (for non-US listings without a SIC). ``fcff_history`` (most recent
    first) lets us flag persistently negative FCF.
    """
    group = classify_sic(sic)
    if group is SectorGroup.UNKNOWN:
        # No SIC — try sector/industry text (e.g. yfinance for NSE/BSE).
        group = classify_text(sector_hint, industry_hint, sic_description)
    flags: list[str] = []

    if group in (SectorGroup.BANK, SectorGroup.INSURANCE, SectorGroup.REIT):
        return SectorClassification(
            sic=sic,
            sic_description=sic_description,
            sector_group=group,
            dcf_applicable=False,
            dcf_status=DCFStatus.NOT_APPLICABLE,
            reason=(
                f"{group.value.title()} ({('SIC ' + str(sic)) if sic is not None else 'by sector'}): "
                "capital structure is core to the business, so a standard unlevered "
                "FCFF DCF is not meaningful. Relying on comps; alternative intrinsic "
                "model recommended."
            ),
            recommended_alt_method=_ALT_METHOD[group],
            flags=["DCF_NOT_APPLICABLE"],
        )

    # Standard / unknown: DCF applies, but check for low-confidence conditions.
    status = DCFStatus.APPLICABLE
    reason = "Standard FCFF DCF applies."
    if group is SectorGroup.UNKNOWN:
        flags.append("SIC_UNKNOWN")
        reason = "SIC unavailable; treating as standard (FCFF DCF applies) — verify manually."

    pre_revenue = latest_revenue is not None and latest_revenue <= 0
    if pre_revenue:
        flags.append("PRE_REVENUE")

    negative_fcf = False
    if fcff_history:
        valued = [f for f in fcff_history if f is not None]
        if valued and all(f < 0 for f in valued):
            negative_fcf = True
            flags.append("PERSISTENT_NEGATIVE_FCF")

    if pre_revenue or negative_fcf:
        status = DCFStatus.LOW_CONFIDENCE
        reason = (
            "FCFF DCF applies but is LOW CONFIDENCE: "
            + ("pre-revenue. " if pre_revenue else "")
            + ("persistently negative FCF. " if negative_fcf else "")
            + "Lean on comps and treat the DCF as directional."
        )

    return SectorClassification(
        sic=sic,
        sic_description=sic_description,
        sector_group=group,
        dcf_applicable=True,
        dcf_status=status,
        reason=reason,
        flags=flags,
    )
