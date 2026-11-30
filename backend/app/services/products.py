"""Resolve a scanned or typed barcode to the key it is stored under in ``products``.

Chains publish ItemCode as they hold it: the same UPC-A item can be stored as 11 or 12
digits (``11210000094``) while the camera reads it as EAN-13 with a leading zero
(``0011210000094``; Vision has no separate UPC-A symbology). An exact lookup then misses a
product that exists.

:func:`resolve_barcode` tries the code as given first. When that misses and the code is all
digits, it tries the same digits without leading zeros and zero-padded to the usual
GTIN lengths (8, 12, 13, 14). Internal codes (``int:<chain>:<code>``) are never derived from
a numeric code here, so a scanned global barcode cannot land on a chain's internal item.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CurrentPrice, Product

GTIN_LENGTHS = (8, 12, 13, 14)


def numeric_variants(code: str) -> list[str]:
    """Other spellings of an all-digits ``code`` (leading zeros removed or added).

    The code itself is not included; non-numeric codes have no variants.
    """
    if not code.isdigit() or not code.isascii():
        return []
    stripped = code.lstrip("0")
    if not stripped:
        return []
    variants = [stripped]
    variants.extend(
        stripped.zfill(length) for length in GTIN_LENGTHS if length > len(stripped)
    )
    return [v for v in dict.fromkeys(variants) if v != code]


def resolve_barcode(session: Session, code: str) -> str | None:
    """The stored ``products.barcode`` for ``code``, or None when nothing matches.

    Among several stored variants, the one sold by the most stores wins, then the shorter
    key, then the lexically smaller one.
    """
    code = code.strip()
    if not code:
        return None
    if session.get(Product, code) is not None:
        return code
    variants = numeric_variants(code)
    if not variants:
        return None
    sellers = (
        select(func.count())
        .select_from(CurrentPrice)
        .where(CurrentPrice.barcode == Product.barcode)
        .scalar_subquery()
    )
    return session.execute(
        select(Product.barcode)
        .where(Product.barcode.in_(variants))
        .order_by(sellers.desc(), func.length(Product.barcode), Product.barcode)
        .limit(1)
    ).scalar_one_or_none()


def get_product(session: Session, code: str) -> Product | None:
    """The ``Product`` for a scanned/typed ``code`` (see :func:`resolve_barcode`)."""
    barcode = resolve_barcode(session, code)
    return None if barcode is None else session.get(Product, barcode)
