"""Valuation engine — pure computation over the normalized schema.

Modules (added across steps 4, 5, 7):
- sector_router.py  : classify company; route banks/insurers/REITs away from
  standard FCFF DCF (DCF_NOT_APPLICABLE) and rely on comps.
- projections.py    : projection-driven model of the forecast period.
- fcff_dcf.py       : FCFF discounting.
- terminal_value.py : Gordon-Growth terminal value (rejects g >= WACC).
- comps.py          : comparable-company multiples (the universal layer).
- sensitivity.py    : 2D WACC x terminal-growth grid.
- football_field.py : min/base/max ranges per method + 52-week range.
- confidence.py     : 0-100 data-completeness scoring and gating.
"""
