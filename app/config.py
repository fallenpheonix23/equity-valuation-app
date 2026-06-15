"""Application configuration.

Centralizes runtime settings so downstream modules (providers, engine, export)
never hardcode things like the EDGAR User-Agent or the confidence threshold.
Values can be overridden via environment variables (prefix ``EVR_``) or a
``.env`` file in the project root.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root = parent of the ``app`` package directory.
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Typed application settings.

    Attributes are intentionally explicit so later steps (EDGAR caching, WACC
    confidence gating, etc.) read from one place.
    """

    model_config = SettingsConfigDict(
        env_prefix="EVR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Service metadata ---
    app_name: str = "equity-valuation-api"

    # --- SEC EDGAR ---
    # SEC REQUIRES a descriptive User-Agent identifying the caller (name + email).
    # Set your own contact via the EVR_EDGAR_USER_AGENT environment variable
    # (or a .env file) before any real use — do not rely on this placeholder.
    edgar_user_agent: str = Field(
        default="equity-valuation-api (set EVR_EDGAR_USER_AGENT to your name + email)",
        description="Sent on every EDGAR request, as required by SEC fair-access policy.",
    )
    edgar_rate_limit_per_sec: int = Field(
        default=8,  # stay under SEC's 10 req/sec ceiling
        description="Client-side cap on EDGAR requests per second.",
    )

    # --- Caching ---
    cache_dir: Path = Field(default=PROJECT_ROOT / ".cache")

    # --- Damodaran static data ---
    damodaran_dir: Path = Field(default=PROJECT_ROOT / "data" / "damodaran")

    # --- Confidence gating ---
    # Below this 0-100 data-completeness score, suppress the precise price target
    # and return a "directional only" flag instead (see core design principle 4).
    confidence_threshold: int = Field(default=60, ge=0, le=100)

    # --- CORS ---
    # Origins allowed to call the API from a browser (e.g. a Netlify frontend).
    # Default "*" is fine for local/dev; set EVR_CORS_ALLOW_ORIGINS to your
    # Netlify URL in production. Accepts a comma-separated string or a list.
    cors_allow_origins: list[str] = Field(default_factory=lambda: ["*"])

    @field_validator("cors_allow_origins", mode="before")
    @classmethod
    def _split_origins(cls, v):
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v


@lru_cache
def get_settings() -> Settings:
    """Return a cached singleton ``Settings`` instance."""
    return Settings()
