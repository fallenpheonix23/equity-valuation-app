"""Normalized, currency-aware Pydantic schema.

``NormalizedFinancials`` and friends define the single contract every provider
produces and every engine module consumes. Missing line items are represented
explicitly (never silently defaulted to 0) so the confidence score can account
for them.

Implemented in build step 2.
"""
