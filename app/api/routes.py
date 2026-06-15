"""API routes: health + valuation.

``/valuation`` endpoints return the full :class:`ValuationReport`. Unknown
tickers yield 404; thin/partial data does not error — the report carries
``warnings``/``errors`` and a confidence-gated price target instead.
"""

from __future__ import annotations

import platform
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse

from app import __version__
from app.config import get_settings
from app.export.excel import workbook_bytes
from app.export.pdf import build_memo_pdf
from app.providers.base import TickerNotFound
from app.schema.report import ValuationReport, ValuationRequest
from app.valuation.orchestrator import build_valuation_report

_XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_INDEX_HTML = Path(__file__).resolve().parent.parent / "web" / "index.html"

router = APIRouter()


@router.get("/", include_in_schema=False)
def home() -> FileResponse:
    """Serve the local web dashboard (single-page app)."""
    return FileResponse(_INDEX_HTML, media_type="text/html")


@router.get("/health", tags=["meta"])
def health() -> dict:
    """Liveness probe. No external calls."""
    settings = get_settings()
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": __version__,
        "python": platform.python_version(),
    }


@router.get("/valuation/{ticker}", response_model=ValuationReport, tags=["valuation"])
def get_valuation(ticker: str) -> ValuationReport:
    """Full valuation report for a US-listed ticker (computed assumptions)."""
    try:
        return build_valuation_report(ticker)
    except TickerNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/valuation", response_model=ValuationReport, tags=["valuation"])
def post_valuation(request: ValuationRequest) -> ValuationReport:
    """Valuation report with optional assumption overrides (growth, WACC, etc.)."""
    try:
        return build_valuation_report(request.ticker, overrides=request.overrides)
    except TickerNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/export/excel/{ticker}", tags=["export"])
def export_excel(ticker: str) -> Response:
    """Download the report as a multi-sheet .xlsx workbook."""
    try:
        report = build_valuation_report(ticker)
    except TickerNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    data = workbook_bytes(report)
    filename = f"{report.ticker}_valuation.xlsx"
    return Response(
        content=data, media_type=_XLSX_MEDIA,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export/pdf/{ticker}", tags=["export"])
def export_pdf(ticker: str) -> Response:
    """Download the one-page investment-memo PDF."""
    try:
        report = build_valuation_report(ticker)
    except TickerNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    data = build_memo_pdf(report)
    filename = f"{report.ticker}_memo.pdf"
    return Response(
        content=data, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
