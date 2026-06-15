"""Data-completeness confidence scoring (0-100) and price-target gating.

Every report carries a 0-100 score reflecting how much of the valuation rests on
real, complete data vs. gaps and placeholders. Below the threshold (default 60,
from settings) the orchestrator suppresses the precise price target and returns
a ``directional_only`` flag instead of a false-precision number.

The score is a weighted blend of independent components, each scored 0-1:

| Component            | Weight | Raw score basis                                  |
|----------------------|-------:|--------------------------------------------------|
| fundamentals         |     35 | latest-period field completeness                 |
| history depth        |     10 | min(years / 3, 1)                                |
| market data          |     15 | (price present + shares present) / 2             |
| beta reliability     |     10 | min(beta observations / 24, 1), 0 if no beta     |
| assumptions quality  |     10 | 1.0 real Damodaran data, 0.4 placeholders        |
| comps availability   |     10 | min(usable peers / 4, 1)                         |
| dcf health           |     10 | applicable+FCF>0 = 1; low-conf = 0.3; n/a = 0.5  |

Weights sum to 100. Pure function — unit-testable.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

_WEIGHTS = {
    "fundamentals": 35,
    "history_depth": 10,
    "market_data": 15,
    "beta_reliability": 10,
    "assumptions_quality": 10,
    "comps_availability": 10,
    "dcf_health": 10,
}


class ConfidenceComponent(BaseModel):
    name: str
    weight: int
    raw_score: float = Field(..., description="0-1 quality for this component.")
    weighted_points: float
    note: Optional[str] = None


class ConfidenceResult(BaseModel):
    score: int = Field(..., ge=0, le=100, description="Overall 0-100 data-completeness score.")
    threshold: int
    directional_only: bool = Field(
        ..., description="True when score < threshold: suppress precise price target."
    )
    components: list[ConfidenceComponent] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def build_confidence(
    *,
    fundamentals_completeness: float,
    years_available: int,
    has_price: bool,
    has_shares: bool,
    beta_observations: int,
    has_beta: bool,
    used_placeholder_assumptions: bool,
    usable_peers: int,
    dcf_applicable: bool,
    dcf_low_confidence: bool = False,
    fcff_positive: Optional[bool] = None,
    threshold: int = 60,
) -> ConfidenceResult:
    """Compute the weighted confidence score and the directional-only gate."""
    raw: dict[str, float] = {}
    notes_map: dict[str, Optional[str]] = {}

    raw["fundamentals"] = _clamp01(fundamentals_completeness)
    notes_map["fundamentals"] = f"{fundamentals_completeness:.0%} of canonical fields populated."

    raw["history_depth"] = _clamp01(years_available / 3.0)
    notes_map["history_depth"] = f"{years_available} fiscal year(s) available."

    raw["market_data"] = (int(has_price) + int(has_shares)) / 2.0
    if not (has_price and has_shares):
        notes_map["market_data"] = "Missing price and/or shares outstanding."

    raw["beta_reliability"] = _clamp01(beta_observations / 24.0) if has_beta else 0.0
    if not has_beta:
        notes_map["beta_reliability"] = "No regression beta; using fallback/bottom-up only."

    raw["assumptions_quality"] = 0.4 if used_placeholder_assumptions else 1.0
    if used_placeholder_assumptions:
        notes_map["assumptions_quality"] = "Cost-of-capital inputs use PLACEHOLDER Damodaran data."

    raw["comps_availability"] = _clamp01(usable_peers / 4.0)
    notes_map["comps_availability"] = f"{usable_peers} usable peer(s)."

    if not dcf_applicable:
        raw["dcf_health"] = 0.5
        notes_map["dcf_health"] = "DCF not applicable for sector; relying on comps."
    elif dcf_low_confidence or fcff_positive is False:
        raw["dcf_health"] = 0.3
        notes_map["dcf_health"] = "DCF low-confidence (negative/uncertain FCF)."
    elif fcff_positive is True:
        raw["dcf_health"] = 1.0
    else:
        raw["dcf_health"] = 0.5
        notes_map["dcf_health"] = "FCF sign unknown."

    components: list[ConfidenceComponent] = []
    total = 0.0
    for name, weight in _WEIGHTS.items():
        rs = raw[name]
        pts = rs * weight
        total += pts
        components.append(
            ConfidenceComponent(
                name=name, weight=weight, raw_score=rs, weighted_points=pts,
                note=notes_map.get(name),
            )
        )

    score = int(round(total))
    directional = score < threshold
    notes = []
    if directional:
        notes.append(
            f"Confidence {score} < threshold {threshold}: precise price target "
            "suppressed; report is DIRECTIONAL ONLY."
        )
    return ConfidenceResult(
        score=score, threshold=threshold, directional_only=directional,
        components=components, notes=notes,
    )
