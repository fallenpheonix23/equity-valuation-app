"""Step 2 tests: companyfacts normalization (no network).

Feeds a hand-built ``companyfacts`` payload through ``normalize_companyfacts``
and asserts concept selection, derived fields, sign handling, missing-marking,
and the never-fabricate rule.
"""

from app.providers.edgar import normalize_companyfacts


def _flow(start, end, val, fy, form="10-K"):
    return {"start": start, "end": end, "val": val, "fy": fy, "fp": "FY", "form": form, "filed": f"{fy}-11-01"}


def _instant(end, val, fy, form="10-K"):
    return {"end": end, "val": val, "fy": fy, "fp": "FY", "form": form, "filed": f"{fy}-11-01"}


def _payload():
    """Two fiscal years (2023, 2024); FY2024 omits cost_of_revenue and all debt."""
    return {
        "entityName": "Testco Inc.",
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {"USD": [
                        _flow("2022-10-01", "2023-09-30", 1000.0, 2023),
                        _flow("2023-10-01", "2024-09-30", 1200.0, 2024),
                        # a quarterly fact that must be ignored (too short):
                        {"start": "2024-07-01", "end": "2024-09-30", "val": 300.0,
                         "fy": 2024, "fp": "Q4", "form": "10-Q", "filed": "2024-10-15"},
                    ]}
                },
                "CostOfGoodsAndServicesSold": {
                    "units": {"USD": [_flow("2022-10-01", "2023-09-30", 600.0, 2023)]}
                },
                "OperatingIncomeLoss": {
                    "units": {"USD": [
                        _flow("2022-10-01", "2023-09-30", 250.0, 2023),
                        _flow("2023-10-01", "2024-09-30", 320.0, 2024),
                    ]}
                },
                "NetIncomeLoss": {
                    "units": {"USD": [
                        _flow("2022-10-01", "2023-09-30", 200.0, 2023),
                        _flow("2023-10-01", "2024-09-30", 260.0, 2024),
                    ]}
                },
                "IncomeTaxExpenseBenefit": {
                    "units": {"USD": [_flow("2023-10-01", "2024-09-30", 60.0, 2024)]}
                },
                "NetCashProvidedByUsedInOperatingActivities": {
                    "units": {"USD": [_flow("2023-10-01", "2024-09-30", 400.0, 2024)]}
                },
                "PaymentsToAcquirePropertyPlantAndEquipment": {
                    "units": {"USD": [_flow("2023-10-01", "2024-09-30", 90.0, 2024)]}
                },
                "Assets": {
                    "units": {"USD": [
                        _instant("2023-09-30", 5000.0, 2023),
                        _instant("2024-09-30", 5500.0, 2024),
                    ]}
                },
                "StockholdersEquity": {
                    "units": {"USD": [_instant("2024-09-30", 3000.0, 2024)]}
                },
                "LongTermDebtNoncurrent": {
                    "units": {"USD": [_instant("2023-09-30", 800.0, 2023)]}
                },
                "DebtCurrent": {
                    "units": {"USD": [_instant("2023-09-30", 200.0, 2023)]}
                },
            }
        },
    }


def test_periods_ordered_recent_first():
    nf = normalize_companyfacts("TEST", "0000000001", _payload())
    assert nf.fiscal_years == [2024, 2023]
    assert nf.company_name == "Testco Inc."
    assert nf.currency == "USD"
    assert nf.source == "EDGAR"


def test_concept_selection_and_values():
    nf = normalize_companyfacts("TEST", "0000000001", _payload())
    fy24 = nf.fiscal_periods[0]
    assert fy24.income_statement.revenue == 1200.0           # full-year, not the Q4 300
    assert fy24.income_statement.operating_income == 320.0
    assert fy24.cash_flow.capital_expenditures == 90.0       # stored positive
    assert fy24.balance_sheet.total_assets == 5500.0
    assert fy24.provenance["income_statement.revenue"] == (
        "RevenueFromContractWithCustomerExcludingAssessedTax"
    )


def test_derived_gross_profit_and_total_debt():
    nf = normalize_companyfacts("TEST", "0000000001", _payload())
    fy23 = nf.fiscal_periods[1]
    # gross profit computed from revenue - cost (not directly reported)
    assert fy23.income_statement.gross_profit == 400.0
    assert fy23.provenance["income_statement.gross_profit"] == "computed(revenue-cost_of_revenue)"
    # total debt computed from short + long
    assert fy23.balance_sheet.total_debt == 1000.0
    assert fy23.provenance["balance_sheet.total_debt"] == "computed(short_term_debt+long_term_debt)"


def test_missing_marked_not_fabricated():
    nf = normalize_companyfacts("TEST", "0000000001", _payload())
    fy24 = nf.fiscal_periods[0]
    # FY2024 has no cost_of_revenue and no debt -> stay None, listed in missing.
    assert fy24.income_statement.cost_of_revenue is None
    assert fy24.balance_sheet.total_debt is None
    assert "income_statement.cost_of_revenue" in fy24.missing
    assert "balance_sheet.total_debt" in fy24.missing
    # never silently zero
    assert fy24.balance_sheet.long_term_debt is None
    assert 0.0 < fy24.completeness < 1.0
