"""FastAPI application entry point.

Run locally with::

    uvicorn app.main:app --reload

Interactive docs are then served at http://127.0.0.1:8000/docs
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.routes import router
from app.config import get_settings


def create_app() -> FastAPI:
    """Application factory — builds and configures the FastAPI instance."""
    settings = get_settings()
    app = FastAPI(
        title="Equity Valuation Report Generator",
        version=__version__,
        description=(
            "Semi-universal equity valuation API (US-listed, v1): comps as the "
            "universal layer, DCF as the conditional layer, with explicit "
            "data-completeness confidence scoring."
        ),
    )
    # CORS so a separately-hosted frontend (e.g. on Netlify) can call the API
    # directly. Netlify's proxy approach (netlify.toml) avoids CORS entirely, but
    # this keeps direct cross-origin calls working too. Configure via
    # EVR_CORS_ALLOW_ORIGINS (comma-separated) for production.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    # Ensure the on-disk cache directory exists for later EDGAR caching.
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    return app


app = create_app()
