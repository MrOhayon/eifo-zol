"""The per-chain adapter type shared by every module in :mod:`scraper.parsers.chains`.

A :class:`ChainAdapter` holds the facts about one chain that a generic parser cannot
read from the XML itself: the upstream scraper name, how to read ``DiscountRate``,
which club labels mark employee-only promotions. The promotion algorithm lives in
:mod:`scraper.parsers.promos` and is the same for all six phase-1 chains, because the
evidence (docs/data-notes.md section 5.2, re-checked per chain module) shows one
``DiscountedPrice`` rule everywhere: **the total price of ``MinQty`` units**. What
differs per chain is only the trust placed in ``DiscountRate``, recorded here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

__all__ = ["ChainAdapter", "RateFormula"]

_ONE = Decimal(1)


class RateFormula(StrEnum):
    """How a chain computes ``DiscountRate`` in its current (``<Groups>``) PromoFull."""

    BUNDLE_PERCENT = "bundle_percent"
    """Plain percent of the bundle's list price:
    ``(1 - DiscountedPrice / (MinQty * ItemPrice)) * 100``, for any ``MinQty``
    (Shufersal, Rami Levy, Carrefour, Yohananof)."""

    LAIBCATALOG = "laibcatalog"
    """The laibcatalog publishing software (Victory, Mahsani Ashuk). Plain percent when
    ``MinQty`` is 1; for ``MinQty > 1`` it matches neither the bundle nor the per-unit
    reading (Victory "2ב14.90 שמנת": rate 8.87 = 2.90 / (14.90 + 17.80)), so it is
    trusted only at ``MinQty`` 1."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ChainAdapter:
    """Chain-specific facts used by the promotion parser.

    Instances are immutable module-level constants (``ADAPTER`` in each chain module),
    looked up by chain code through :func:`scraper.parsers.chains.get_adapter`.
    """

    chain_code: str
    """13-digit ``ChainID`` (GS1 company prefix) as in the file headers."""
    slug: str | None
    """``ScraperFactory`` enum name (``chains.slug``), e.g. ``SHUFERSAL``; ``None`` for the
    generic fallback adapter."""
    scraper_class: str | None
    """Upstream scraper class name, which is also the ``data/samples`` / fixture folder."""
    name_he: str | None
    """Chain name in Hebrew as the chain publishes it in its Stores file."""
    rate_formula: RateFormula = RateFormula.BUNDLE_PERCENT
    """How ``DiscountRate`` is computed in the current layout (see :class:`RateFormula`)."""
    legacy_rate_divisor: Decimal = Decimal(100)
    """Divisor turning a legacy-layout (``XmlDocVersion``, no ``<Groups>``) ``DiscountRate``
    into percent. The spec (Schedule 3) says hundredths of a percent, and Yohananof's
    legacy files follow it (``10000`` = 100%)."""
    legacy_weighted_price_per_kg: bool = True
    """Legacy layout only: when ``IsWeightedPromo`` is 1, ``DiscountedPrice`` is already the
    per-kg price and ``DiscountedPricePerMida`` is the ``MinQty`` total."""
    employee_pattern: str = r"(?<!מ)עובדים"
    """Regex that marks an employee-only promotion in ``PromotionDescription`` or in the
    club label (Mahsani "****שטראוס 15% הנחה עובדים", Yohananof club
    "1 - מועדון עובדים"). The regulations exclude employee promotions from the files;
    such promotions are dropped (docs/open-questions.md 6). The look-behind keeps
    "מעובדים" (processed, as in "בשר מעובד") from matching."""

    club_description_pattern: str | None = None
    """Regex on ``PromotionDescription`` that marks a club-only promotion even when its
    ``ClubID`` says 0 (everyone). ``None`` = trust ``ClubID`` alone."""
    midnight_is_placeholder: bool = False
    """True when ``PromotionStartDateTime`` / ``PromotionEndDateTime`` always carry
    ``T00:00:00`` as a placeholder time (Mahsani Ashuk). Then the separate
    ``PromotionStartHour`` / ``PromotionEndHour`` supplies the time when present, and an
    end date without an hour means the end of that day (the end date is inclusive)."""

    def is_employee_text(self, text: str | None) -> bool:
        """True when ``text`` names an employee-only promotion or club."""
        return bool(text) and re.search(self.employee_pattern, text) is not None

    def is_club_text(self, description: str | None) -> bool:
        """True when ``description`` marks a club-only promotion (see
        :attr:`club_description_pattern`)."""
        if not description or self.club_description_pattern is None:
            return False
        return re.search(self.club_description_pattern, description) is not None

    def rate_trusted(self, min_qty: Decimal) -> bool:
        """True when ``DiscountRate`` is a plain percent for a bundle of ``min_qty``."""
        if self.rate_formula is RateFormula.BUNDLE_PERCENT:
            return True
        return min_qty == _ONE
