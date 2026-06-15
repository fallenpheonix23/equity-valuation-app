"""Valuation assumptions and cost-of-capital inputs.

- damodaran.py : loader for bundled static CSVs (industry unlevered betas,
  equity risk premium by country, marginal tax rate by country).
- capm.py      : cost of equity via CAPM (rf + beta * ERP), bottom-up relevered
  beta as default with regression beta reported alongside.
- wacc.py      : market-value-weighted WACC; cost of debt method tracked.

Implemented in build step 4.
"""
