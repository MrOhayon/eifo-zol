"""Effective price of a product at one store: list price vs. promotions.

Pure ``Decimal`` functions, no database access. Used by the basket optimizer and by the
product detail endpoint (``best_public_price`` / ``best_club_price``).

Promotion semantics (docs/contracts.md section 5, docs/data-notes.md section 5.2):

* ``PromoTerms.discounted_price`` is the promo price of ONE unit (or 1 kg), exactly as
  ``promotions.discounted_price`` stores it (the parser writes
  ``PromoRec.discounted_price_per_unit``). It is never divided by ``min_qty`` again.
  A bundle of ``min_qty`` units therefore costs ``discounted_price * min_qty``. Because
  the column is NUMERIC(10,2), "3 for 10" is stored as 3.33 and its bundle costs 9.99;
  :func:`bundle_price` recovers the exact 10.00 when the description says "3 ב-10".
* ``min_qty`` NULL, or below 0.1 (the 0.01 "any quantity" sentinel used on weighted
  items), means the promo price applies to any quantity, unit by unit.
* Otherwise the promo applies in whole multiples of ``min_qty``; the remainder is charged
  at list price. ``max_qty`` caps the quantity bought at the promo price.
* A weighed product (price per kg, ``weighted``) is not sold in bundles: once ``qty``
  reaches ``min_qty`` kg the promo's per-kg price applies to the whole weight up to
  ``max_qty``, the rest at list price ("2 ק"ג ב-110" bought as 2 kg costs 110.00; 1.5 kg
  of a "5.90 לק"ג עד 3.4 ק"ג" avocado costs 8.85).
* A single-unit promo (effective ``min_qty`` 1) without a ``discounted_price`` but with a
  plain percent ``discount_rate`` (0 < rate < 100) costs ``list_price * (1 - rate / 100)``
  per unit. With ``min_qty`` > 1 a missing price means "no total price" (1+1 on the
  cheaper item, second item at half) and DiscountRate is not reliable (data-notes 5.2),
  so such rows are never priced.
* Rows that are not shelf prices are never priced: ``reward_type == 0`` ("no promotion"),
  ``discounted_price == 0`` (gift / coupon), ``is_gift``, ``min_qty >= 100`` (basket
  thresholds such as Rami Levy 5990).
* The validity window is ``starts_at <= at <= ends_at``; a NULL bound is open.
* Club promos (``club_only``) count only when the caller allows clubs for that chain.
* Cheapest option wins. On a tie the list price wins (no promo reported); between promos
  of equal cost a public promo beats a club promo, then the lower id wins.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")
ZERO = Decimal(0)
ONE = Decimal(1)
HUNDRED = Decimal(100)

# MinQty below this is the "any quantity" sentinel (0.01 / 0.010 on weighted items).
ANY_QTY_THRESHOLD = Decimal("0.1")
# MinQty at or above this is a basket-amount threshold, not a quantity.
BASKET_THRESHOLD_QTY = Decimal(100)
# RewardType 0 = "בלא מבצע" (no promotion) per Schedule 4.
NO_PROMOTION_REWARD_TYPE = 0

# "3 ב-10", "2ב 24", "4ב12.50", "200ב15" (grams), "2 ב- 14.90".
_N_FOR_X = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*-?\s*ב\s*-?\s*(\d+(?:\.\d+)?)")


def money(value: Decimal) -> Decimal:
    """Round to cents, half up."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        raise TypeError("prices must be Decimal, never float")
    return Decimal(str(value))


@dataclass(frozen=True, slots=True)
class PromoTerms:
    """One promotion as far as pricing is concerned (a ``promotions`` row)."""

    id: int
    discounted_price: Decimal | None
    """Per-unit (or per-kg) promo price, as stored in ``promotions.discounted_price``."""
    min_qty: Decimal | None = None
    max_qty: Decimal | None = None
    """Cap on the quantity sold at the promo price. The DB has no column for it yet."""
    discount_rate: Decimal | None = None
    reward_type: int | None = None
    club_only: bool = False
    is_gift: bool = False
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        for name in ("discounted_price", "min_qty", "max_qty", "discount_rate"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, Decimal):
                object.__setattr__(self, name, _dec(value))

    @classmethod
    def from_row(cls, row: Any) -> PromoTerms:
        """Build from an ORM ``Promotion``, a SQL row or a mapping with the same names.

        ``max_qty`` is read when present (``promotions.max_qty`` since migration 0003).
        """
        get = (
            row.get
            if isinstance(row, Mapping)
            else lambda k, d=None: getattr(row, k, d)
        )
        return cls(
            id=int(get("id")),
            discounted_price=_dec(get("discounted_price")),
            min_qty=_dec(get("min_qty")),
            max_qty=_dec(get("max_qty")),
            discount_rate=_dec(get("discount_rate")),
            reward_type=get("reward_type"),
            club_only=bool(get("club_only", False)),
            is_gift=bool(get("is_gift", False)),
            starts_at=get("starts_at"),
            ends_at=get("ends_at"),
            description=get("description"),
        )

    @property
    def any_quantity(self) -> bool:
        """True when the promo price applies unit by unit, with no bundle size."""
        return self.min_qty is None or self.min_qty < ANY_QTY_THRESHOLD

    @property
    def effective_min_qty(self) -> Decimal:
        """Bundle size used for pricing (1 for the "any quantity" case)."""
        return ONE if self.any_quantity else self.min_qty  # type: ignore[return-value]


@dataclass(frozen=True, slots=True)
class LineResult:
    """Cheapest way to buy ``qty`` units at one store."""

    total: Decimal
    """Line total in shekels, rounded to cents."""
    promo: PromoTerms | None
    """The promotion used, or None when the list price is cheapest."""


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def is_in_window(promo: PromoTerms, at: datetime) -> bool:
    """``starts_at <= at <= ends_at``; NULL bounds are open. Naive datetimes are UTC."""
    at = _aware(at)
    if promo.starts_at is not None and _aware(promo.starts_at) > at:
        return False
    if promo.ends_at is not None and _aware(promo.ends_at) < at:
        return False
    return True


def is_shelf_promo(promo: PromoTerms) -> bool:
    """Structural guards: False for rows that are never a shelf price (see module doc)."""
    if promo.reward_type == NO_PROMOTION_REWARD_TYPE:
        return False
    if promo.is_gift:
        return False
    if promo.min_qty is not None and promo.min_qty >= BASKET_THRESHOLD_QTY:
        return False
    if promo.max_qty is not None and promo.max_qty <= ZERO:
        return False
    dp = promo.discounted_price
    if dp is not None:
        return dp > ZERO
    return _percent_applies(promo)


def _percent_applies(promo: PromoTerms) -> bool:
    """A plain percent off one unit: no price, 0 < rate < 100, bundle size 1."""
    rate = promo.discount_rate
    return (
        promo.discounted_price is None
        and rate is not None
        and ZERO < rate < HUNDRED
        and promo.effective_min_qty == ONE
    )


def is_valid_promo(promo: PromoTerms, *, at: datetime, club_allowed: bool) -> bool:
    """Usable now: in its date window, a shelf price, and not a club promo unless
    ``club_allowed`` (the user is a member of this store's chain club)."""
    if promo.club_only and not club_allowed:
        return False
    return is_in_window(promo, at) and is_shelf_promo(promo)


def valid_promos(
    promos: Iterable[PromoTerms], *, at: datetime, club_allowed: bool
) -> list[PromoTerms]:
    """The promos of ``promos`` that pass :func:`is_valid_promo`."""
    return [p for p in promos if is_valid_promo(p, at=at, club_allowed=club_allowed)]


def promo_unit_price(promo: PromoTerms, list_price: Decimal) -> Decimal | None:
    """Promo price of one unit (unrounded for percent promos), or None if not derivable."""
    dp = promo.discounted_price
    if dp is not None:
        return dp if dp > ZERO else None
    if _percent_applies(promo):
        return list_price * (HUNDRED - promo.discount_rate) / HUNDRED  # type: ignore[operator]
    return None


def bundle_price(promo: PromoTerms, list_price: Decimal) -> Decimal | None:
    """Price of one bundle of ``effective_min_qty`` units at the promo.

    ``per_unit * min_qty``, except that an "N ב-X" description with N == min_qty and
    X / N within half a cent of the stored per-unit price yields exactly X (undoing the
    2-decimal rounding of the stored per-unit value).
    """
    unit = promo_unit_price(promo, list_price)
    if unit is None:
        return None
    size = promo.effective_min_qty
    computed = unit * size
    if promo.discounted_price is not None and size > ONE and promo.description:
        for match in _N_FOR_X.finditer(promo.description):
            n, x = Decimal(match.group(1)), Decimal(match.group(2))
            if n == size and abs(x / n - unit) <= Decimal("0.005"):
                return x
    return computed


def promo_line_total(
    promo: PromoTerms, list_price: Decimal, qty: Decimal, *, weighted: bool = False
) -> Decimal | None:
    """Unrounded cost of ``qty`` units when ``promo`` is used, or None if it does not
    apply (``qty`` below ``min_qty``, ``max_qty`` below one bundle, no usable price).

    Whole bundles of ``min_qty`` (up to ``max_qty``) at the promo price, the rest at
    ``list_price``. In the "any quantity" case every unit up to ``max_qty`` gets the
    promo price.
    """
    if qty <= ZERO:
        return None
    eligible = qty if promo.max_qty is None else min(qty, promo.max_qty)
    unit = promo_unit_price(promo, list_price)
    if unit is None:
        return None
    if promo.any_quantity or weighted:
        # A weighed promo with a real minimum (1.5 kg) needs that weight; the "any
        # quantity" sentinel (MinQty 0.01) applies to 0.5 kg of avocado too.
        below_min = (
            weighted and not promo.any_quantity and qty < promo.effective_min_qty
        )
        if eligible <= ZERO or below_min:
            return None
        return eligible * unit + (qty - eligible) * list_price
    size = promo.effective_min_qty
    bundles = (eligible / size).to_integral_value(rounding=ROUND_FLOOR)
    if bundles < ONE:
        return None
    bundle = bundle_price(promo, list_price)
    if bundle is None:
        return None
    promo_units = bundles * size
    return bundles * bundle + (qty - promo_units) * list_price


def _tie_key(promo: PromoTerms) -> tuple[int, int]:
    return (1 if promo.club_only else 0, promo.id)


def effective_line(
    list_price: Decimal,
    qty: Decimal,
    promos: Iterable[PromoTerms],
    *,
    club_allowed: bool,
    at: datetime | None = None,
    weighted: bool = False,
) -> LineResult:
    """Cheapest of ``list_price * qty`` and every valid promotion for ``qty``.

    ``promos`` may contain invalid, expired or club promos: they are filtered here.
    ``at`` defaults to now (UTC). ``weighted``: ``qty`` is kg of a weighed product.
    """
    when = at if at is not None else datetime.now(UTC)
    best_total = money(list_price * qty)
    best_key: tuple[int, int] | None = None
    best_promo: PromoTerms | None = None
    for promo in valid_promos(promos, at=when, club_allowed=club_allowed):
        raw = promo_line_total(promo, list_price, qty, weighted=weighted)
        if raw is None:
            continue
        total = money(raw)
        key = _tie_key(promo)
        if total < best_total or (
            best_promo is not None and total == best_total and key < best_key  # type: ignore[operator]
        ):
            best_total, best_promo, best_key = total, promo, key
    return LineResult(total=best_total, promo=best_promo)


def best_unit_price(
    list_price: Decimal,
    promos: Iterable[PromoTerms],
    *,
    club_allowed: bool,
    at: datetime | None = None,
) -> tuple[Decimal, PromoTerms | None]:
    """Lowest per-unit price reachable at this store, with the promo that gives it.

    A bundle promo counts at its per-unit price (buying exactly ``min_qty`` units).
    """
    when = at if at is not None else datetime.now(UTC)
    best = money(list_price)
    best_promo: PromoTerms | None = None
    best_key: tuple[int, int] | None = None
    for promo in valid_promos(promos, at=when, club_allowed=club_allowed):
        bundle = bundle_price(promo, list_price)
        if bundle is None:
            continue
        unit = money(bundle / promo.effective_min_qty)
        key = _tie_key(promo)
        if unit < best or (
            best_promo is not None and unit == best and key < best_key  # type: ignore[operator]
        ):
            best, best_promo, best_key = unit, promo, key
    return best, best_promo


def best_prices(
    list_price: Decimal,
    promos: Iterable[PromoTerms],
    club_allowed: bool,
    *,
    at: datetime | None = None,
) -> tuple[Decimal, Decimal | None]:
    """``(best_public_price, best_club_price)`` per unit, rounded to cents.

    * public = min(list price, per-unit price of every valid non-club promo).
    * club = min(public, every valid club promo), returned only when ``club_allowed``
      is True and a club promo is strictly cheaper than ``public``; otherwise None.

    For product detail, pass ``club_allowed=True`` to always show the club row, or
    ``chain_id in club_chains`` to show it only to members.
    """
    when = at if at is not None else datetime.now(UTC)
    items = list(promos)
    public, _ = best_unit_price(list_price, items, club_allowed=False, at=when)
    if not club_allowed:
        return public, None
    club, promo = best_unit_price(list_price, items, club_allowed=True, at=when)
    if promo is not None and promo.club_only and club < public:
        return public, club
    return public, None


def display_unit_price(promo: PromoTerms, list_price: Decimal) -> Decimal | None:
    """Per-unit promo price for the API ``Promo.discounted_price`` (2 decimals)."""
    bundle = bundle_price(promo, list_price)
    if bundle is None:
        return None
    return money(bundle / promo.effective_min_qty)
