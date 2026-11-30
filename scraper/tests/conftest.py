"""Shared pytest setup for scraper tests: repo root on sys.path and fixture lookup."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
"""Trimmed real files, one folder per upstream scraper class name."""

CHAINS = (
    "MahsaniAShukNewSource",
    "RamiLevy",
    "Shufersal",
    "VictoryNewSource",
    "YaynotBitanAndCarrefour",
    "Yohananof",
)
"""Fixture folders (upstream ``ScraperFactory`` class names) present in ``FIXTURES_DIR``."""


def fixture_files(chain: str, prefix: str) -> list[Path]:
    """All fixture files of ``chain`` whose name starts with ``prefix`` (case-sensitive).

    ``prefix`` is ``"Stores"``, ``"PriceFull"`` or ``"PromoFull"``. Sorted by name.
    """
    return sorted(p for p in (FIXTURES_DIR / chain).glob(f"{prefix}*") if p.is_file())


def fixture_file(chain: str, prefix: str) -> Path:
    """The single fixture file of ``chain`` with ``prefix``; for Yohananof PromoFull the
    current-layout file (the legacy ``PromoFull0000000000000-...`` sorts first)."""
    files = fixture_files(chain, prefix)
    if not files:
        raise FileNotFoundError(f"no {prefix} fixture for {chain} in {FIXTURES_DIR}")
    return files[-1]


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES_DIR
