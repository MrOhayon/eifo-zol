"""Parse Promo / PromoFull files into :class:`~scraper.parsers.common.PromoRec` records.

Layouts (all six phase-1 chains, ``data/samples`` 2026-11-29; docs/data-notes.md 2, 5)::

    current (every chain today)                 legacy (Yohananof XmlDocVersion 19)
    Root/{ChainID, SubChainID, StoreID}         Root/{XmlDocVersion, ChainId, StoreId}
      Promotions/Promotion/                       Promotions/Promotion/
        {PromotionID, PromotionDescription,         {PromotionId, PromotionDescription,
         PromotionStartDateTime, ...EndDateTime,     PromotionStartDate + ...StartHour,
         PromotionUpdateTime, ClubID,                PromotionUpdateDate, RewardType,
         AdditionalIsCoupon}                         MinQty, DiscountedPrice, DiscountRate,
        Groups/Group/{DiscountType}                  IsWeightedPromo,
          PromotionItems/PromotionItem/              AdditionalRestrictions/AdditionalIsCoupon}
            {ItemCode, ItemType, RewardType,        PromotionItems/Item/{ItemCode, ItemType}
             MinQty, MaxQty, DiscountRate,          Clubs/ClubId (repeatable)
             DiscountedPrice}

Each item field is read from the PromotionItem first, then its Group, then the
Promotion, so one code path serves both layouts. A layout is *legacy* when the
Promotion has no ``<Groups>``.

Promotion price rule (data-notes 5.2, re-verified per chain in
:mod:`scraper.parsers.chains`): ``DiscountedPrice`` is the **total price of MinQty
units**, so the per-unit price is ``DiscountedPrice / MinQty``. ``MinQty`` below 0.1
(the 0.01 "any quantity" sentinel on weighted items) or empty counts as 1. Legacy
weighted promotions (``IsWeightedPromo`` 1) publish the per-kg price directly.

Every PromotionItem is classified into one of three kinds (:class:`PricingKind`):

* ``FIXED``: a per-unit promo price (``discounted_price_per_unit``).
* ``PERCENT``: a percent off the store's list price (``discount_rate``, plain percent,
  ``discounted_price_per_unit`` None). The per-unit price is computed at load / query
  time as ``list_price * (1 - rate / 100)`` (:func:`effective_unit_price`, and
  ``backend/app/services/pricing.py``). Used for a published rate without a price
  (legacy "קיזוז אריזה" 4.57%) and to collapse promotions whose items share one rate
  but have per-item prices (Shufersal "תו זהב 5% הנחה מותג שופרסל", Carrefour
  "מגוון סירים ב 60%"), when every collapsed DiscountedPrice equals the rate applied to
  that store's list price to the agora.
* ``INFO``: stored for display but never priced. Both ``discounted_price_per_unit`` and
  ``discount_rate`` are None on these records (the published rate is dropped on purpose
  so nothing downstream can price them). Reasons (:class:`InfoReason`): coupon
  (``AdditionalIsCoupon`` 1; there is no coupon column, open-questions 9),
  ``RewardType`` 0 ("no promotion"), a ``RewardType`` outside Schedule 4 (12,
  open-questions 8), no price, gift / free item (``DiscountedPrice`` 0, or no price with
  rate 100), ``MinQty`` >= 100 (basket thresholds such as Rami Levy 5990), a minimum
  basket spend (``Group/MinPurchaseAmount`` above 0 on any group of the promotion, legacy
  ``MinPurchaseAmnt``, or "מעל <amount>" in the description; see below), a promotion
  with a "buy" group (a group whose items are all ``RewardType`` 0 next to a group with
  other rows: the price needs the other group's items), "second / cheapest item" wording
  ("השני", "השלישי", "הזול") in the description or in ``Remarks``, a promo total above the list
  total, ``MinQty`` > 1 with ``DiscountedPrice`` equal to the list price and nothing
  confirming it (the "buy" side of an N+M row), and the ambiguous per-unit-looking row
  of data-notes 5.2 rule 2.

  "N+M" in a description is deliberately *not* a guard: the structural rules above
  already catch every N+M row in the samples (RewardType 0 buy rows, DP 0 free rows,
  DP == list price), and the digits-plus-digits pattern also hits valid fixed prices
  (Rami Levy "זוג מחבתות 26+20 ס מ ... ב49.90", Mahsani "קוואדר 250+50גר ב15.90ש",
  Rami Levy "סוכריות פז 1+3 מילויים 2ב22").

  One departure from data-notes 5.2 rule 5: a total above the list total is priced when
  ``MinQty`` is not 1, DP is below the list price and the rate matches the per-unit
  reading ``1 - DP / ItemPrice``; then DP is the per-unit (per-kg) price. Shufersal
  "קטיף 4.90 פלפל אדום" (MinQty 0.10, DP 4.90, ItemPrice 10.90/kg, rate 55) and three
  more "קטיף 4.90" rows; no other row in the samples qualifies.

The price-dependent checks need the store's list prices: pass ``list_prices``
(barcode -> ``ItemPrice`` of the same store). With it, promotion items without a
price in that store are dropped (data-notes 5.2 rule 7; they would also violate the
``promotion_items -> products`` FK), and an item whose key is missing but whose
ItemCode is priced under the other ItemType takes the price file's key (the two files
of one store disagree on ItemType for some codes). Without ``list_prices`` only the
structural rules apply, every item is kept, and keys follow the promo file's ItemType.

``<Promotion>`` elements that repeat a PromotionID are merged first: laibcatalog
(Victory, Mahsani) writes one element per item (Victory 009: 394 IDs repeated, up to
50 times; Mahsani 001: 693 IDs, the employee promotion 640 times), with identical
promotion-level fields. Elements of one ID whose promotion-level fields differ are
kept apart (and always get variant codes).

One Promotion can yield several :class:`PromoRec` records ("variants"): its items
are grouped by their pricing terms (kind, per-unit price or rate, MinQty, MaxQty,
RewardType, gift). A Promotion with a single variant keeps its ``PromotionID`` as
``promo_code``; with several, each variant's code is ``<PromotionID>~<8 hex>``, a
stable hash of its terms, so ``UNIQUE (store_id, promo_code)`` holds and the same
variant gets the same code in tomorrow's file. A barcode priced by a FIXED or PERCENT
variant is removed from the same promotion's INFO variants, and a barcode is listed in
only one INFO variant (the gift one when an N+M promotion lists it as both the buy row
and the free row).

Minimum basket spend. Every chain fills ``Group/MinPurchaseAmount`` on promotions that
need a basket total ("ב7.90 מעל 75", "ב1.90ש"ח מעל299ש"): Rami Levy 001 has 139
groups with 75-100, Carrefour 002 26 with 99, Victory 009 64 with 100, Mahsani 001/097
19/60, Yohananof 001 15, Shufersal 036 46 (coupons and "SBOX" included). The threshold
can sit on the RewardType 0 "buy" group only (Rami Levy 0001427903 "דאו אקס ... 4.90מעל
99מ2": group 1 99.00, the priced group 0.00), so the promotion's threshold is the maximum
over all its groups (and all laibcatalog elements of one PromotionID). Such a price is
not a shelf price for a one-item basket and the DB has no threshold column, so the whole
promotion is INFO (``BASKET_THRESHOLD``). Four promotions state the threshold only in
the description (Rami Levy 0001432284 "קולגייט מקס פרש ב5.90 מעל 99 מו2" and 0001395016,
Mahsani 097 9992252 / 999231 "מעל100ש"), hence the description guard; every "מעל
<digits>" in the samples is a basket threshold.

Purchase limit. ``MaxQty`` is the published cap. When it is empty, the promotion-level
``RedemptionLimit`` (redemptions per customer; Shufersal / Yohananof 0 = unlimited)
gives ``max_qty = RedemptionLimit * bundle size``: Rami Levy "רד בול 250 מ ל 4ב10 מו8"
(RL 2, MinQty 4 -> 8), "טונה בודד 2ב7.40 מו8" (RL 4, MinQty 2), "קמח מנופה 3ב10 מו6"
(RL 2, MinQty 3), Yohananof "רד בול עד 6 יח" (RL 2, MinQty 3), and Rami Levy's own
MaxQty equals RL on its 241 weighted "מו3" rows (MinQty 0.010 -> bundle 1).

Promotions are dropped entirely when they are employee-only (description or club label
matches the adapter's employee pattern; docs/open-questions.md 6) or end up with no
items.

``club_only`` is True when any club code in ``ClubID`` / ``Clubs/ClubId`` is not 0
(Schedule 3: 0 = everyone). Forms handled: ``0``, ``0 - כלל הלקוחות``,
``2=מועדון קרפור אשראי``, ``(2=..|2=..)``, Rami Levy's ``((2=..))&(3=..|3=..)``;
Carrefour's ``(0=..|0=..)`` is public (open-questions 7). A non-empty value with no
readable code is treated as club-only, so a price that cannot be attributed to everyone
is never shown as public.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from pathlib import Path

from lxml import etree

from scraper.parsers.chains import ChainAdapter, get_adapter
from scraper.parsers.common import (
    FileHeader,
    PromoRec,
    child,
    children,
    clean_text,
    first_value,
    iter_named,
    load_xml,
    parse_datetime,
    parse_file_name,
    path_text,
    product_key,
    quantize_price,
    quantize_unit_price,
    read_header,
    record_fields,
    to_decimal,
    to_int,
)

__all__ = [
    "InfoReason",
    "ItemPricing",
    "ItemTerms",
    "PricingKind",
    "PromoStats",
    "PromosFile",
    "bundle_size",
    "classify_item",
    "club_codes",
    "describes_bundle",
    "effective_unit_price",
    "parse_promos",
    "parse_promos_root",
]

ZERO = Decimal(0)
ONE = Decimal(1)
HUNDRED = Decimal(100)
CENT = Decimal("0.01")
ANY_QTY_THRESHOLD = Decimal("0.1")
"""``MinQty`` below this is the "any quantity" sentinel (0.01 / 0.010)."""
BASKET_THRESHOLD_QTY = Decimal(100)
"""``MinQty`` at or above this is a basket-amount threshold, not a quantity."""
SPEC_REWARD_TYPES = frozenset(range(1, 12))
"""Priceable RewardType codes of Schedule 4 (0 = no promotion; 12 is not in the spec)."""
RATE_TOLERANCE = ONE
"""Percentage points within which a ``DiscountRate`` "matches" a computed reading."""

# "N ב-X": "2ב17.80", "2 ב-24", "2ב  -24-", and Shufersal's "ב2-ב 120 שח" / "ב3- ב 55".
_N_FOR_X = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*-?\s*ב\s*-?\s*(\d+(?:\.\d+)?)")
_SECOND_ITEM = re.compile(r"השני|השלישי|הזול")
_SPEND_THRESHOLD = re.compile(r"מעל\s*\d+")
_CLUB_CODE = re.compile(r"(?:^|[(|&])[\s(]*(\d+)(?=\s*(?:=|-|\)|\||&|$))")
_DATE_ONLY = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$")


class PricingKind(StrEnum):
    """How a promotion item is priced (see the module docstring)."""

    FIXED = "fixed"
    PERCENT = "percent"
    INFO = "info"


class InfoReason(StrEnum):
    """Why an item is stored as INFO (not priced)."""

    COUPON = "coupon"
    NO_PROMOTION = "reward_type_0"
    UNKNOWN_REWARD_TYPE = "unknown_reward_type"
    NO_PRICE = "no_price"
    GIFT = "gift"
    BASKET_THRESHOLD = "basket_threshold"
    BUY_GROUP = "buy_group"
    SECOND_ITEM = "second_item"
    ABOVE_LIST_PRICE = "above_list_price"
    UNCONFIRMED_LIST_PRICE = "unconfirmed_list_price"
    AMBIGUOUS_PER_UNIT = "ambiguous_per_unit"


@dataclass(frozen=True, slots=True, kw_only=True)
class ItemTerms:
    """The pricing fields of one PromotionItem, parsed (item, then group, then promo)."""

    barcode: str
    """:func:`~scraper.parsers.common.product_key` of the item."""
    reward_type: int | None
    """``RewardType`` as published."""
    min_qty: Decimal | None
    """``MinQty`` as published (0.01 sentinel kept)."""
    max_qty: Decimal | None
    """``MaxQty``, else ``RedemptionLimit`` times the bundle size; None when both are
    empty or 0."""
    discounted_price: Decimal | None
    """``DiscountedPrice`` as published (the MinQty total, or per kg in legacy weighted)."""
    discount_rate: Decimal | None
    """``DiscountRate`` in plain percent (legacy hundredths already divided)."""
    price_per_kg: bool = False
    """True when ``discounted_price`` is already per kg (legacy ``IsWeightedPromo`` 1)."""
    legacy: bool = False
    """True for the legacy (no ``<Groups>``) layout."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ItemPricing:
    """Classification of one item (see :func:`classify_item`)."""

    kind: PricingKind
    per_unit: Decimal | None = None
    """FIXED: unrounded per-unit (or per-kg) promo price."""
    rate: Decimal | None = None
    """PERCENT: percent off the list price. FIXED: the published rate (informative)."""
    reason: InfoReason | None = None
    """INFO: why the item is not priced."""
    is_gift: bool = False
    """True for a free / gift item (``DiscountedPrice`` 0, or no price with rate 100)."""


@dataclass(slots=True)
class PromoStats:
    """Counters for one parsed file (for logs and ``ingested_files``)."""

    promotion_elements_seen: int = 0
    """``<Promotion>`` elements in the file."""
    promotions_seen: int = 0
    """Distinct PromotionIDs (laibcatalog repeats one ID per item element)."""
    promotions_emitted: int = 0
    """Number of :class:`PromoRec` records (variants) returned."""
    employee_promotions_skipped: int = 0
    promotions_without_items: int = 0
    promotions_without_id: int = 0
    items_seen: int = 0
    items_invalid: int = 0
    """Rejected by ``product_key`` (e.g. Shufersal coupon rows with an empty ItemType) or
    an all-zero ItemCode."""
    items_not_in_store: int = 0
    """Dropped because ``list_prices`` was given and has no price for the barcode."""
    items_retyped: int = 0
    """Matched to ``list_prices`` under the other ItemType (the price file's key wins)."""
    kinds: Counter[str] = field(default_factory=Counter)
    """Items per :class:`PricingKind` (before the INFO de-duplication)."""
    info_reasons: Counter[str] = field(default_factory=Counter)
    """INFO items per :class:`InfoReason`."""
    bad_values: int = 0
    """Unparseable numbers or dates replaced by None."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PromosFile:
    """Everything a Promo / PromoFull file yields."""

    header: FileHeader
    """Identity from the file content (authoritative over the file name)."""
    file_name: str | None
    """Base file name when known."""
    file_ts: datetime | None
    """Publication time from the file name (hint only)."""
    adapter: ChainAdapter
    """The chain adapter that was applied."""
    legacy_layout: bool
    """True when any Promotion used the legacy (no ``<Groups>``) layout."""
    promotions: tuple[PromoRec, ...]
    stats: PromoStats


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------


def bundle_size(min_qty: Decimal | None) -> Decimal:
    """Pricing bundle size: ``min_qty``, or 1 when it is empty or the 0.01 sentinel."""
    if min_qty is None or min_qty < ANY_QTY_THRESHOLD:
        return ONE
    return min_qty


def club_codes(raw: str | None) -> tuple[int, ...]:
    """Club codes in a ``ClubID`` value, in order (see the module docstring for forms)."""
    text = clean_text(raw)
    if text is None:
        return ()
    return tuple(int(m.group(1)) for m in _CLUB_CODE.finditer(text))


def _club_only(raw: str | None) -> bool:
    if clean_text(raw) is None:
        return False
    codes = club_codes(raw)
    if not codes:
        return True
    return any(code != 0 for code in codes)


def describes_bundle(description: str | None, size: Decimal, total: Decimal) -> bool:
    """True when ``description`` has an "N ב-X" with N == ``size`` and X == ``total``."""
    if not description:
        return False
    for match in _N_FOR_X.finditer(description):
        if Decimal(match.group(1)) == size and Decimal(match.group(2)) == total:
            return True
    return False


def effective_unit_price(promo: PromoRec, list_price: Decimal | None) -> Decimal | None:
    """Per-unit promo price of ``promo`` at a store whose list price is ``list_price``.

    FIXED records return ``discounted_price_per_unit``; PERCENT records return
    ``list_price * (1 - discount_rate / 100)`` rounded to 4 decimals (None without a
    list price); INFO records return None.
    """
    if promo.discounted_price_per_unit is not None:
        return promo.discounted_price_per_unit
    rate = promo.discount_rate
    if rate is None or list_price is None or not (ZERO < rate < HUNDRED):
        return None
    return quantize_unit_price(list_price * (HUNDRED - rate) / HUNDRED)


def _rate_matches(rate: Decimal | None, reading: Decimal) -> bool:
    return rate is not None and abs(reading - rate) <= RATE_TOLERANCE


def _info(reason: InfoReason, *, is_gift: bool = False) -> ItemPricing:
    return ItemPricing(kind=PricingKind.INFO, reason=reason, is_gift=is_gift)


# --------------------------------------------------------------------------------------
# Item classification
# --------------------------------------------------------------------------------------


def classify_item(
    terms: ItemTerms,
    *,
    description: str | None,
    coupon: bool,
    list_price: Decimal | None,
    adapter: ChainAdapter,
    remarks: str | None = None,
    min_purchase: Decimal | None = None,
    buy_group: bool = False,
) -> ItemPricing:
    """Classify one promotion item as FIXED, PERCENT or INFO (data-notes 5.2 rules).

    ``list_price`` is the item's ``ItemPrice`` at the same store, or None when unknown
    (then the price-dependent guards are skipped). ``remarks`` is the promotion's
    ``Remarks``; ``min_purchase`` the promotion's largest ``MinPurchaseAmount``;
    ``buy_group`` is True when the promotion has a group of RewardType 0 rows only next
    to a group with other rows (see the module docstring).
    """
    size = bundle_size(terms.min_qty)
    rate = terms.discount_rate
    dp = terms.discounted_price
    rate_trusted = terms.legacy or adapter.rate_trusted(size)

    if coupon:
        return _info(InfoReason.COUPON)
    if terms.reward_type == 0:
        return _info(InfoReason.NO_PROMOTION)
    if terms.reward_type is not None and terms.reward_type not in SPEC_REWARD_TYPES:
        # RewardType 12 (Shufersal "SBOX מבצע כרטיס אשראי", Carrefour "גימלאי 50 ש ח
        # מתנה לחג") is not in Schedule 4: stored, not priced (open-questions 8).
        return _info(InfoReason.UNKNOWN_REWARD_TYPE)
    free = dp == ZERO or (dp is None and rate == HUNDRED)
    if any(text and _SECOND_ITEM.search(text) for text in (description, remarks)):
        # Before the percent branch: legacy Yohananof "שמפו/מרכך ... השני ב50% הנחה"
        # publishes rate 50 without a price, which is not 50% off every unit. Yohananof
        # 376200 "גרנולה בטעמים  50% הנחה" says "הזול מביניהם" only in Remarks.
        return _info(InfoReason.SECOND_ITEM, is_gift=free)
    if (min_purchase is not None and min_purchase > ZERO) or (
        description and _SPEND_THRESHOLD.search(description)
    ):
        # Needs a minimum basket total (Carrefour 0011460865 "סוגת אורז פרסי" 8.90 with
        # MinPurchaseAmount 99.00): never a shelf price.
        return _info(InfoReason.BASKET_THRESHOLD, is_gift=free)
    if buy_group:
        # Yohananof 376200: group 1 RewardType 0 at the list price (the "buy" side),
        # group 2 RewardType 10 at 50% (the cheaper unit).
        return _info(InfoReason.BUY_GROUP, is_gift=free)
    if dp is None:
        if rate is not None and ZERO < rate < HUNDRED and rate_trusted:
            return ItemPricing(kind=PricingKind.PERCENT, rate=rate)
        gift = rate == HUNDRED
        return _info(InfoReason.GIFT if gift else InfoReason.NO_PRICE, is_gift=gift)
    if dp <= ZERO:
        return _info(InfoReason.GIFT, is_gift=dp == ZERO)
    if terms.min_qty is not None and terms.min_qty >= BASKET_THRESHOLD_QTY:
        return _info(InfoReason.BASKET_THRESHOLD)

    per_unit = dp if terms.price_per_kg else dp / size
    bundle_total = dp * size if terms.price_per_kg else dp
    if list_price is not None and list_price > ZERO:
        if bundle_total > size * list_price:
            # Impossible as a MinQty total. When the rate says DP is the per-unit price
            # (Shufersal "קטיף 4.90 פלפל אדום": MinQty 0.10 kg, DP 4.90, ItemPrice
            # 10.90/kg, rate 55 = 1 - 4.90 / 10.90), that is the only reading left.
            if (
                not terms.price_per_kg
                and size != ONE
                and dp < list_price
                and rate_trusted
                and _rate_matches(rate, (ONE - dp / list_price) * HUNDRED)
            ):
                return ItemPricing(kind=PricingKind.FIXED, per_unit=dp, rate=rate)
            return _info(InfoReason.ABOVE_LIST_PRICE)
        if size > ONE and bundle_total == list_price:
            bundle_reading = (ONE - bundle_total / (size * list_price)) * HUNDRED
            confirmed = describes_bundle(description, size, bundle_total) or (
                rate_trusted and _rate_matches(rate, bundle_reading)
            )
            if not confirmed:
                return _info(InfoReason.UNCONFIRMED_LIST_PRICE)
        if (
            not terms.price_per_kg
            and size != ONE
            and per_unit < list_price / 2
            and _rate_matches(rate, (ONE - dp / list_price) * HUNDRED)
        ):
            return _info(InfoReason.AMBIGUOUS_PER_UNIT)
    return ItemPricing(kind=PricingKind.FIXED, per_unit=per_unit, rate=rate)


def _percent_consistent(
    terms: ItemTerms, pricing: ItemPricing, list_price: Decimal | None, adapter: ChainAdapter
) -> bool:
    """True when a FIXED item's price is exactly its rate applied to the list price."""
    rate = pricing.rate
    if list_price is None or rate is None or not (ZERO < rate < HUNDRED):
        return False
    size = bundle_size(terms.min_qty)
    if not (terms.legacy or adapter.rate_trusted(size)):
        return False
    published = quantize_price(pricing.per_unit * size)  # type: ignore[operator]
    expected = (size * list_price * (HUNDRED - rate) / HUNDRED).quantize(
        CENT, rounding=ROUND_HALF_UP
    )
    return abs(published - expected) <= CENT


# --------------------------------------------------------------------------------------
# Promotion parsing
# --------------------------------------------------------------------------------------


def _decimal(text: str | None, stats: PromoStats) -> Decimal | None:
    try:
        return to_decimal(text)
    except ValueError:
        stats.bad_values += 1
        return None


def _integer(text: str | None, stats: PromoStats) -> int | None:
    try:
        return to_int(text)
    except ValueError:
        stats.bad_values += 1
        return None


def _flag(text: str | None) -> bool:
    cleaned = clean_text(text)
    return cleaned is not None and cleaned.lower() in ("1", "true", "yes")


def _datetime(
    value: str | None,
    hour: str | None,
    stats: PromoStats,
    *,
    end: bool = False,
    midnight_is_placeholder: bool = False,
) -> datetime | None:
    """Parse a promotion date (see :attr:`ChainAdapter.midnight_is_placeholder`)."""
    try:
        parsed = parse_datetime(value, hour)
    except ValueError:
        stats.bad_values += 1
        return None
    if parsed is None:
        return None
    text = clean_text(value) or ""
    bare_date = _DATE_ONLY.match(text) is not None
    placeholder = (
        midnight_is_placeholder
        and not bare_date
        and (parsed.hour, parsed.minute, parsed.second, parsed.microsecond) == (0, 0, 0, 0)
    )
    if placeholder and clean_text(hour) is not None:
        try:
            return parse_datetime(parsed.date().isoformat(), hour)
        except ValueError:
            stats.bad_values += 1
            return parsed
    if end and clean_text(hour) is None and (bare_date or placeholder):
        # A bare (or placeholder-midnight) end date means the whole day.
        parsed = parsed.replace(hour=23, minute=59, second=59)
    return parsed


def _raw_club(promotion: etree._Element, fields_: dict[str, str | None]) -> str | None:
    raw = first_value(fields_, "ClubID")
    if raw is not None:
        return raw
    clubs = child(promotion, "Clubs")
    if clubs is None:
        return None
    values = [clean_text(c.text) for c in children(clubs, "ClubId", "ClubID")]
    joined = "|".join(v for v in values if v)
    return joined or None


def _coupon(promotion: etree._Element, fields_: dict[str, str | None]) -> bool:
    value = first_value(fields_, "AdditionalIsCoupon")
    if value is None:
        value = path_text(promotion, "AdditionalRestrictions/AdditionalIsCoupon")
    return _flag(value)


def _item_elements(
    promotion: etree._Element,
) -> Iterator[tuple[etree._Element, dict[str, str | None]]]:
    """``(item, group_fields)`` for every item of a promotion, in document order."""
    groups = child(promotion, "Groups")
    if groups is not None:
        for group in children(groups, "Group"):
            group_fields = record_fields(group)
            container = child(group, "PromotionItems")
            if container is None:
                continue
            for item in children(container, "PromotionItem", "Item"):
                yield item, group_fields
        return
    container = child(promotion, "PromotionItems")
    if container is not None:
        for item in children(container, "Item", "PromotionItem"):
            yield item, {}


def _groups(promotion: etree._Element) -> list[etree._Element]:
    groups = child(promotion, "Groups")
    return [] if groups is None else list(children(groups, "Group"))


def _min_purchase(
    promotion: etree._Element, pf: dict[str, str | None], stats: PromoStats
) -> Decimal | None:
    """Largest minimum basket spend of one ``<Promotion>`` element, or None.

    ``Group/MinPurchaseAmount`` of every group plus a promotion-level value
    (``MinPurchaseAmount``, or legacy Yohananof ``MinPurchaseAmnt``).
    """
    values = [_decimal(first_value(pf, "MinPurchaseAmount", "MinPurchaseAmnt"), stats)]
    for group in _groups(promotion):
        values.append(_decimal(first_value(record_fields(group), "MinPurchaseAmount"), stats))
    present = [v for v in values if v is not None]
    return max(present) if present else None


def _group_reward_types(
    promotion: etree._Element, pf: dict[str, str | None], stats: PromoStats
) -> list[set[int | None]]:
    """The item ``RewardType`` values of each group of one ``<Promotion>``."""
    out: list[set[int | None]] = []
    for group in _groups(promotion):
        group_fields = record_fields(group)
        container = child(group, "PromotionItems")
        if container is None:
            continue
        types = {
            _integer(_value("RewardType", record_fields(item), group_fields, pf), stats)
            for item in children(container, "PromotionItem", "Item")
        }
        if types:
            out.append(types)
    return out


def _has_buy_group(groups: list[set[int | None]]) -> bool:
    """True when one group is RewardType 0 only and another group has other rows."""
    return any(types == {0} for types in groups) and any(types - {0} for types in groups)


def _value(
    name: str,
    item: dict[str, str | None],
    group: dict[str, str | None],
    promo: dict[str, str | None],
) -> str | None:
    return first_value(item, name) or first_value(group, name) or first_value(promo, name)


@dataclass(frozen=True, slots=True, kw_only=True)
class _PromoHead:
    """Promotion-level fields of one ``<Promotion>`` element."""

    description: str | None
    remarks: str | None
    raw_club: str | None
    coupon: bool
    starts_at: datetime | None
    ends_at: datetime | None
    updated_at: datetime | None

    @property
    def signature(self) -> tuple[object, ...]:
        return (
            self.description,
            self.remarks,
            self.raw_club,
            self.coupon,
            self.starts_at.isoformat() if self.starts_at else None,
            self.ends_at.isoformat() if self.ends_at else None,
            self.updated_at.isoformat() if self.updated_at else None,
        )


def _read_head(
    promotion: etree._Element,
    pf: dict[str, str | None],
    stats: PromoStats,
    adapter: ChainAdapter,
) -> _PromoHead:
    placeholder = adapter.midnight_is_placeholder
    return _PromoHead(
        description=first_value(pf, "PromotionDescription"),
        remarks=first_value(pf, "Remarks"),
        raw_club=_raw_club(promotion, pf),
        coupon=_coupon(promotion, pf),
        starts_at=_datetime(
            first_value(pf, "PromotionStartDateTime", "PromotionStartDate"),
            first_value(pf, "PromotionStartHour"),
            stats,
            midnight_is_placeholder=placeholder,
        ),
        ends_at=_datetime(
            first_value(pf, "PromotionEndDateTime", "PromotionEndDate"),
            first_value(pf, "PromotionEndHour"),
            stats,
            end=True,
            midnight_is_placeholder=placeholder,
        ),
        updated_at=_datetime(
            first_value(pf, "PromotionUpdateTime", "PromotionUpdateDate"), None, stats
        ),
    )


@dataclass(slots=True)
class _Unit:
    """All ``<Promotion>`` elements of one PromotionID that share the same head.

    laibcatalog (Victory, Mahsani) writes one ``<Promotion>`` element per item and repeats
    the PromotionID (Mahsani 001: "מאפין אחווה 45 גרם 10ב13" is several elements of one
    ID, the employee promotion 640), so elements are merged by PromotionID before the
    variants are built.
    """

    head: _PromoHead
    elements: list[tuple[etree._Element, dict[str, str | None]]] = field(default_factory=list)


@dataclass(slots=True)
class _Variant:
    key: tuple[object, ...]
    pricing: ItemPricing
    terms: ItemTerms
    barcodes: list[str] = field(default_factory=list)
    rates: set[Decimal | None] = field(default_factory=set)


def _variant_key(terms: ItemTerms, pricing: ItemPricing) -> tuple[object, ...]:
    if pricing.kind is PricingKind.FIXED:
        price: Decimal | None = quantize_unit_price(pricing.per_unit)  # type: ignore[arg-type]
    elif pricing.kind is PricingKind.PERCENT:
        price = pricing.rate
    else:
        price = None
    return (
        pricing.kind.value,
        str(price) if price is not None else None,
        str(terms.min_qty) if terms.min_qty is not None else None,
        str(terms.max_qty) if terms.max_qty is not None else None,
        terms.reward_type,
        pricing.is_gift,
    )


def _variant_code(promo_id: str, key: tuple[object, ...]) -> str:
    digest = hashlib.blake2s(repr(key).encode("utf-8"), digest_size=4).hexdigest()
    return f"{promo_id}~{digest}"


def _retyped_key(barcode: str, item_code: str, chain_code: str) -> str | None:
    """The product key of ``item_code`` under the other ItemType, or None."""
    other_type = 1 if barcode.startswith("int:") else 0
    try:
        return product_key(other_type, item_code, chain_code)
    except ValueError:
        return None


def _classify_element(
    promotion: etree._Element,
    pf: dict[str, str | None],
    *,
    head: _PromoHead,
    chain_code: str,
    adapter: ChainAdapter,
    list_prices: Mapping[str, Decimal] | None,
    stats: PromoStats,
    min_purchase: Decimal | None = None,
    buy_group: bool = False,
) -> list[tuple[ItemTerms, ItemPricing, Decimal | None]]:
    """Classify every item of one ``<Promotion>`` element.

    ``min_purchase`` and ``buy_group`` cover every element of the PromotionID (see
    :func:`parse_promos_root`)."""
    legacy = child(promotion, "Groups") is None
    weighted_per_kg = (
        legacy
        and adapter.legacy_weighted_price_per_kg
        and _flag(first_value(pf, "IsWeightedPromo"))
    )
    rate_divisor = adapter.legacy_rate_divisor if legacy else ONE
    out: list[tuple[ItemTerms, ItemPricing, Decimal | None]] = []
    for item, group_fields in _item_elements(promotion):
        stats.items_seen += 1
        f = record_fields(item)
        item_code = first_value(f, "ItemCode")
        try:
            if item_code is None or (item_code.isdigit() and int(item_code) == 0):
                raise ValueError("all-zero ItemCode")
            barcode = product_key(first_value(f, "ItemType"), item_code, chain_code)
        except ValueError:
            stats.items_invalid += 1
            continue
        list_price: Decimal | None = None
        if list_prices is not None:
            list_price = list_prices.get(barcode)
            if list_price is None:
                # The store's price file decides the product key: Yohananof types 102
                # weighted meat codes 1 in PromoFull but 0 in PriceFull (406169
                # "שוקיים מקוצר"), Shufersal 25 codes the other way round.
                other = _retyped_key(barcode, item_code, chain_code)
                if other is not None and other in list_prices:
                    barcode, list_price = other, list_prices[other]
                    stats.items_retyped += 1
                else:
                    stats.items_not_in_store += 1
                    continue
        rate = _decimal(_value("DiscountRate", f, group_fields, pf), stats)
        if rate is not None:
            rate = rate / rate_divisor
        min_qty = _decimal(_value("MinQty", f, group_fields, pf), stats)
        max_qty = _decimal(_value("MaxQty", f, group_fields, pf), stats)
        if max_qty is None or max_qty <= ZERO:
            # RedemptionLimit counts redemptions (bundles) per customer.
            limit = _decimal(_value("RedemptionLimit", f, group_fields, pf), stats)
            max_qty = limit * bundle_size(min_qty) if limit is not None else None
        terms = ItemTerms(
            barcode=barcode,
            reward_type=_integer(_value("RewardType", f, group_fields, pf), stats),
            min_qty=min_qty,
            max_qty=max_qty if max_qty is not None and max_qty > ZERO else None,
            discounted_price=_decimal(_value("DiscountedPrice", f, group_fields, pf), stats),
            discount_rate=rate,
            price_per_kg=weighted_per_kg,
            legacy=legacy,
        )
        pricing = classify_item(
            terms,
            description=head.description,
            coupon=head.coupon,
            list_price=list_price,
            adapter=adapter,
            remarks=head.remarks,
            min_purchase=min_purchase,
            buy_group=buy_group,
        )
        out.append((terms, pricing, list_price))
    return out


def _build_variants(
    classified: list[tuple[ItemTerms, ItemPricing, Decimal | None]],
    *,
    adapter: ChainAdapter,
    stats: PromoStats,
) -> list[_Variant]:
    """Collapse shared-percent prices, drop INFO duplicates and group items into variants."""
    fixed_prices = {
        quantize_unit_price(p.per_unit)  # type: ignore[arg-type]
        for _, p, _ in classified
        if p.kind is PricingKind.FIXED
    }
    if len(fixed_prices) > 1:
        for index, (terms, pricing, list_price) in enumerate(classified):
            if pricing.kind is PricingKind.FIXED and _percent_consistent(
                terms, pricing, list_price, adapter
            ):
                classified[index] = (
                    terms,
                    ItemPricing(kind=PricingKind.PERCENT, rate=pricing.rate),
                    list_price,
                )

    priced = {t.barcode for t, p, _ in classified if p.kind is not PricingKind.INFO}
    # An N+M promotion lists each item twice (the RewardType 0 "buy" row and the free
    # row); show it once, as the gift when there is one.
    gifted = {t.barcode for t, p, _ in classified if p.kind is PricingKind.INFO and p.is_gift}
    shown_info: set[str] = set()
    variants: dict[tuple[object, ...], _Variant] = {}
    for terms, pricing, _ in classified:
        stats.kinds[pricing.kind.value] += 1
        if pricing.kind is PricingKind.INFO:
            stats.info_reasons[pricing.reason.value if pricing.reason else "unknown"] += 1
            if terms.barcode in priced or terms.barcode in shown_info:
                continue
            if terms.barcode in gifted and not pricing.is_gift:
                continue
            shown_info.add(terms.barcode)
        key = _variant_key(terms, pricing)
        variant = variants.get(key)
        if variant is None:
            variant = variants[key] = _Variant(key=key, pricing=pricing, terms=terms)
        if terms.barcode not in variant.barcodes:
            variant.barcodes.append(terms.barcode)
        variant.rates.add(pricing.rate)
    return list(variants.values())


def _record(
    variant: _Variant,
    *,
    code: str,
    head: _PromoHead,
    header: FileHeader,
    adapter: ChainAdapter,
) -> PromoRec:
    pricing, terms = variant.pricing, variant.terms
    if pricing.kind is PricingKind.FIXED:
        per_unit: Decimal | None = quantize_unit_price(pricing.per_unit)  # type: ignore[arg-type]
        rate = next(iter(variant.rates)) if len(variant.rates) == 1 else None
    elif pricing.kind is PricingKind.PERCENT:
        per_unit, rate = None, pricing.rate
    else:
        per_unit, rate = None, None
    return PromoRec(
        chain_code=header.chain_code or "",
        store_code=header.store_code or "",
        promo_code=code,
        description=head.description,
        starts_at=head.starts_at,
        ends_at=head.ends_at,
        min_qty=terms.min_qty,
        max_qty=terms.max_qty,
        discounted_price_per_unit=per_unit,
        discount_rate=rate,
        reward_type=terms.reward_type,
        club_only=_club_only(head.raw_club) or adapter.is_club_text(head.description),
        is_gift=pricing.is_gift,
        barcodes=tuple(variant.barcodes),
        updated_at=head.updated_at,
        raw_club_id=head.raw_club,
    )


def parse_promos_root(
    root: etree._Element,
    *,
    list_prices: Mapping[str, Decimal] | None = None,
    file_name: str | None = None,
    adapter: ChainAdapter | None = None,
    store_code: str | None = None,
) -> PromosFile:
    """Parse an already loaded Promo / PromoFull root element.

    ``list_prices`` maps barcodes (:func:`~scraper.parsers.common.product_key`) to the
    same store's current ``ItemPrice``; see the module docstring for its effect.
    ``adapter`` overrides the lookup by the header's chain code. ``store_code``
    overrides the header's ``StoreID`` (records and :attr:`PromosFile.header`; see
    :func:`scraper.parsers.pipeline.file_store_code`). Raises ``ValueError`` when the
    header has no chain or store code.
    """
    header = read_header(root)
    if header.chain_code is None:
        raise ValueError("promo file has no ChainID in its header")
    if store_code is not None and store_code != header.store_code:
        header = replace(header, store_code=store_code)
    if header.store_code is None:
        raise ValueError("promo file has no StoreID in its header")
    chosen = adapter or get_adapter(header.chain_code)
    stats = PromoStats()

    # PromotionID -> head signature -> unit, in document order.
    units: dict[str, dict[tuple[object, ...], _Unit]] = {}
    legacy = False
    for promotion in iter_named(root, "Promotion"):
        stats.promotion_elements_seen += 1
        if child(promotion, "Groups") is None:
            legacy = True
        pf = record_fields(promotion)
        promo_id = first_value(pf, "PromotionID")
        if promo_id is None:
            stats.promotions_without_id += 1
            continue
        head = _read_head(promotion, pf, stats, chosen)
        by_head = units.setdefault(promo_id, {})
        unit = by_head.get(head.signature)
        if unit is None:
            unit = by_head[head.signature] = _Unit(head=head)
        unit.elements.append((promotion, pf))

    records: list[PromoRec] = []
    for promo_id, by_head in units.items():
        stats.promotions_seen += 1
        built: list[tuple[_PromoHead, list[_Variant]]] = []
        for unit in by_head.values():
            head = unit.head
            if chosen.is_employee_text(head.description) or chosen.is_employee_text(head.raw_club):
                stats.employee_promotions_skipped += 1
                continue
            thresholds = [
                value
                for promotion, pf in unit.elements
                if (value := _min_purchase(promotion, pf, stats)) is not None
            ]
            buy_group = _has_buy_group(
                [
                    types
                    for promotion, pf in unit.elements
                    for types in _group_reward_types(promotion, pf, stats)
                ]
            )
            classified: list[tuple[ItemTerms, ItemPricing, Decimal | None]] = []
            for promotion, pf in unit.elements:
                classified.extend(
                    _classify_element(
                        promotion,
                        pf,
                        head=head,
                        chain_code=header.chain_code,
                        adapter=chosen,
                        list_prices=list_prices,
                        stats=stats,
                        min_purchase=max(thresholds) if thresholds else None,
                        buy_group=buy_group,
                    )
                )
            variants = _build_variants(classified, adapter=chosen, stats=stats)
            if not variants:
                stats.promotions_without_items += 1
                continue
            built.append((head, variants))
        total = sum(len(variants) for _, variants in built)
        for head, variants in built:
            for variant in variants:
                if total == 1:
                    code = promo_id
                elif len(by_head) == 1:
                    code = _variant_code(promo_id, variant.key)
                else:
                    code = _variant_code(promo_id, head.signature + variant.key)
                records.append(
                    _record(variant, code=code, head=head, header=header, adapter=chosen)
                )

    stats.promotions_emitted = len(records)
    info = parse_file_name(file_name) if file_name else None
    return PromosFile(
        header=header,
        file_name=info.file_name if info else None,
        file_ts=info.file_ts if info else None,
        adapter=chosen,
        legacy_layout=legacy,
        promotions=tuple(records),
        stats=stats,
    )


def parse_promos(
    source: str | Path | bytes,
    *,
    list_prices: Mapping[str, Decimal] | None = None,
    file_name: str | None = None,
    adapter: ChainAdapter | None = None,
    store_code: str | None = None,
) -> PromosFile:
    """Parse a Promo / PromoFull file (path or bytes, plain or gzip/zip).

    ``file_name`` defaults to the path's name when ``source`` is a path.
    """
    if file_name is None and isinstance(source, (str, Path)):
        file_name = Path(source).name
    root = load_xml(source)
    return parse_promos_root(
        root, list_prices=list_prices, file_name=file_name, adapter=adapter, store_code=store_code
    )
