"""Step 8 tests: Excel + PDF export produce valid, openable files (no network)."""

from io import BytesIO

from openpyxl import load_workbook

from app.export.excel import build_workbook, workbook_bytes
from app.export.pdf import build_memo_pdf


def test_excel_has_expected_sheets(sample_report):
    wb = build_workbook(sample_report)
    expected = {"Summary", "Assumptions", "DCF", "Comps", "Sensitivity",
                "Football Field", "Financials"}
    assert expected.issubset(set(wb.sheetnames))
    # Summary sheet carries the company title in A1.
    assert sample_report.ticker in wb["Summary"]["A1"].value


def test_excel_bytes_roundtrip(sample_report):
    data = workbook_bytes(sample_report)
    assert data[:2] == b"PK"  # xlsx is a zip
    wb = load_workbook(BytesIO(data))
    # DCF sheet has the projected-FCFF header row.
    dcf = wb["DCF"]
    headers = [dcf.cell(row=3, column=c).value for c in range(1, 5)]
    assert headers == ["Year", "Projected FCFF", "Discount factor", "PV of FCFF"]


def test_pdf_is_valid(sample_report):
    data = build_memo_pdf(sample_report)
    assert data[:5] == b"%PDF-"
    assert len(data) > 1000  # non-trivial document
    assert data.rstrip().endswith(b"%%EOF")


def test_exports_handle_thin_report(sample_report):
    # Strip optional sections to simulate a thin ticker; exports must not crash.
    sample_report.dcf = None
    sample_report.sensitivity = None
    sample_report.comps = None
    sample_report.football_field = None
    xlsx = workbook_bytes(sample_report)
    pdf = build_memo_pdf(sample_report)
    assert xlsx[:2] == b"PK"
    assert pdf[:5] == b"%PDF-"
