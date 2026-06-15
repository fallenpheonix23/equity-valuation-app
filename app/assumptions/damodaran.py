"""Loader for bundled Damodaran static datasets.

Three CSVs under ``data/damodaran/`` feed the cost-of-capital engine:

* ``unlevered_betas.csv``  — industry unlevered (asset) betas
* ``erp_by_country.csv``   — equity risk premium (+ country risk premium)
* ``tax_by_country.csv``   — marginal corporate tax rate

If a file is missing, this module writes a small **PLACEHOLDER** CSV (clearly
marked, with a TODO) so the app runs out of the box — but every lookup returns a
``found``/``is_placeholder`` flag so confidence scoring can flag estimates built
on placeholder data rather than the real downloads.

Source (replace placeholders with real exports):
https://pages.stern.nyu.edu/~adamodar/New_Home_Page/data.html
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

import pandas as pd

from app.config import get_settings

DEFAULT_COUNTRY = "United States"

# --- Placeholder contents (clearly approximate; replace with real Damodaran data) ---
_PLACEHOLDER_HEADER = (
    "# PLACEHOLDER DATA — approximate values, NOT the real Damodaran dataset.\n"
    "# TODO: replace with the real export from\n"
    "#   https://pages.stern.nyu.edu/~adamodar/New_Home_Page/data.html\n"
)

_PLACEHOLDER_BETAS = [
    ("Computers/Peripherals", 1.05),
    ("Software (System & Application)", 1.10),
    ("Semiconductor", 1.40),
    ("Retail (General)", 0.95),
    ("Banks (Regional)", 0.55),
    ("R.E.I.T.", 0.65),
    ("Total Market", 0.90),
]
_PLACEHOLDER_ERP = [
    # country, equity_risk_premium, country_risk_premium
    ("United States", 0.046, 0.0),
    ("United Kingdom", 0.050, 0.004),
    ("Germany", 0.048, 0.002),
    ("India", 0.072, 0.026),
]
_PLACEHOLDER_TAX = [
    ("United States", 0.25),
    ("United Kingdom", 0.25),
    ("Germany", 0.30),
    ("India", 0.2517),
]


@dataclass(frozen=True)
class Lookup:
    """Result of a Damodaran lookup, carrying provenance for confidence scoring."""

    value: Optional[float]
    found: bool
    is_placeholder: bool
    key: str
    note: Optional[str] = None


def _write_csv(path: Path, header_cols: str, rows: list[tuple]) -> None:
    lines = [_PLACEHOLDER_HEADER, header_cols + "\n"]
    for row in rows:
        lines.append(",".join(str(c) for c in row) + "\n")
    path.write_text("".join(lines))


def ensure_placeholder_files(directory: Optional[Path] = None) -> dict[str, bool]:
    """Create any missing dataset CSVs as placeholders. Returns {file: created}."""
    directory = directory or get_settings().damodaran_dir
    directory.mkdir(parents=True, exist_ok=True)
    created: dict[str, bool] = {}

    specs = {
        "unlevered_betas.csv": ("industry,unlevered_beta", _PLACEHOLDER_BETAS),
        "erp_by_country.csv": ("country,equity_risk_premium,country_risk_premium", _PLACEHOLDER_ERP),
        "tax_by_country.csv": ("country,marginal_tax_rate", _PLACEHOLDER_TAX),
    }
    for name, (cols, rows) in specs.items():
        path = directory / name
        if not path.exists():
            _write_csv(path, cols, rows)
            created[name] = True
        else:
            created[name] = False
    return created


def _is_placeholder_file(path: Path) -> bool:
    try:
        with path.open() as fh:
            return fh.readline().startswith("# PLACEHOLDER")
    except OSError:
        return False


@lru_cache
def _load(name: str) -> tuple[pd.DataFrame, bool]:
    """Load a dataset CSV (creating a placeholder if absent). Cached."""
    directory = get_settings().damodaran_dir
    ensure_placeholder_files(directory)
    path = directory / name
    df = pd.read_csv(path, comment="#")
    return df, _is_placeholder_file(path)


def get_unlevered_beta(industry: str) -> Lookup:
    """Look up an industry's unlevered (asset) beta (case-insensitive exact match)."""
    df, placeholder = _load("unlevered_betas.csv")
    match = df[df["industry"].str.casefold() == industry.casefold()]
    if match.empty:
        return Lookup(None, found=False, is_placeholder=placeholder, key=industry,
                      note=f"Industry {industry!r} not in dataset.")
    return Lookup(float(match.iloc[0]["unlevered_beta"]), True, placeholder, industry)


def get_equity_risk_premium(country: str = DEFAULT_COUNTRY) -> Lookup:
    """Look up the total equity risk premium for a country."""
    df, placeholder = _load("erp_by_country.csv")
    match = df[df["country"].str.casefold() == country.casefold()]
    if match.empty:
        return Lookup(None, found=False, is_placeholder=placeholder, key=country,
                      note=f"Country {country!r} not in ERP dataset.")
    return Lookup(float(match.iloc[0]["equity_risk_premium"]), True, placeholder, country)


# Coarse SIC -> Damodaran industry mapping (v1). Falls back to "Total Market".
# TODO: expand to Damodaran's full industry taxonomy.
_SIC_INDUSTRY_RULES: list[tuple[int, int, str]] = [
    (3570, 3579, "Computers/Peripherals"),
    (3670, 3679, "Semiconductor"),
    (7370, 7379, "Software (System & Application)"),
    (5200, 5999, "Retail (General)"),
    (6000, 6199, "Banks (Regional)"),
    (6798, 6798, "R.E.I.T."),
]


def industry_for_sic(sic: Optional[int]) -> str:
    """Map a SIC code to a Damodaran industry label (default 'Total Market')."""
    if sic is not None:
        for lo, hi, industry in _SIC_INDUSTRY_RULES:
            if lo <= sic <= hi:
                return industry
    return "Total Market"


def get_marginal_tax_rate(country: str = DEFAULT_COUNTRY) -> Lookup:
    """Look up the marginal corporate tax rate for a country."""
    df, placeholder = _load("tax_by_country.csv")
    match = df[df["country"].str.casefold() == country.casefold()]
    if match.empty:
        return Lookup(None, found=False, is_placeholder=placeholder, key=country,
                      note=f"Country {country!r} not in tax dataset.")
    return Lookup(float(match.iloc[0]["marginal_tax_rate"]), True, placeholder, country)
