"""Per-chain adapters: what the generic parsers cannot read from the XML itself.

One module per phase-1 chain; each defines ``ADAPTER`` (a :class:`ChainAdapter`) and
records, in its docstring, the evidence for that chain's promotion price semantics
(checked against the 2026-11-29 samples in ``data/samples``). Look adapters up by the
chain code from the file header with :func:`get_adapter`; an unknown chain gets
:data:`GENERIC`, which applies the regulation defaults.
"""

from __future__ import annotations

from scraper.parsers.chains import (
    carrefour,
    mahsani_ashuk,
    rami_levy,
    shufersal,
    victory,
    yohananof,
)
from scraper.parsers.chains.base import ChainAdapter, RateFormula
from scraper.parsers.common import normalize_chain_code

__all__ = [
    "ADAPTERS",
    "GENERIC",
    "ChainAdapter",
    "RateFormula",
    "adapter_for_slug",
    "get_adapter",
]

ADAPTERS: dict[str, ChainAdapter] = {
    module.ADAPTER.chain_code: module.ADAPTER
    for module in (shufersal, rami_levy, yohananof, carrefour, victory, mahsani_ashuk)
}
"""Phase-1 adapters by 13-digit chain code."""

GENERIC = ChainAdapter(chain_code="", slug=None, scraper_class=None, name_he=None)
"""Fallback for chains without an adapter: Schedule 3 semantics (DiscountedPrice is the
MinQty total, DiscountRate a plain percent of the bundle)."""

_BY_SLUG = {a.slug: a for a in ADAPTERS.values() if a.slug}


def get_adapter(chain_code: str | None) -> ChainAdapter:
    """Adapter for ``chain_code`` (any formatting :func:`normalize_chain_code` accepts),
    or :data:`GENERIC` when the chain has none."""
    code = normalize_chain_code(chain_code)
    if code is None:
        return GENERIC
    return ADAPTERS.get(code, GENERIC)


def adapter_for_slug(slug: str) -> ChainAdapter:
    """Adapter for a ``ScraperFactory`` name (``SHUFERSAL``); raises ``KeyError`` if unknown."""
    return _BY_SLUG[slug.upper()]
