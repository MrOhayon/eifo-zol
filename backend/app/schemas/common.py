"""Shared field types for API schemas.

Prices are ``Decimal`` internally and serialized as strings:

* ``Money``      -> exactly 2 decimals, e.g. ``"12.50"``
* ``UnitPrice``  -> exactly 4 decimals, e.g. ``"9.4700"`` (price per kg / liter)
* ``Quantity``   -> plain decimal without padding or exponent, e.g. ``"2"``, ``"1.32"``

Serializers run in both python and json mode so that ``jsonable_encoder``
never turns a Decimal into a float.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

CENT = Decimal("0.01")
UNIT_PRICE_STEP = Decimal("0.0001")

Channel = Literal["store", "online"]
ALL_CHANNELS: tuple[Channel, ...] = ("store", "online")


def money_str(value: Decimal) -> str:
    """Format a Decimal as a 2-decimal string (half-up rounding)."""
    return str(Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP))


def unit_price_str(value: Decimal) -> str:
    """Format a Decimal as a 4-decimal string (half-up rounding)."""
    return str(Decimal(value).quantize(UNIT_PRICE_STEP, rounding=ROUND_HALF_UP))


def quantity_str(value: Decimal) -> str:
    """Format a Decimal without trailing zeros and never in exponent notation."""
    d = Decimal(value)
    if d == d.to_integral_value():
        return format(d.quantize(Decimal(1)), "f")
    return format(d.normalize(), "f")


def to_money(value: Decimal | int | str) -> Decimal:
    """Round a value to cents as a Decimal (for arithmetic results)."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


Money = Annotated[
    Decimal, PlainSerializer(money_str, return_type=str, when_used="always")
]
UnitPrice = Annotated[
    Decimal, PlainSerializer(unit_price_str, return_type=str, when_used="always")
]
Quantity = Annotated[
    Decimal, PlainSerializer(quantity_str, return_type=str, when_used="always")
]

# Input variants with validation.
PositiveQuantity = Annotated[
    Decimal,
    Field(gt=0, le=10000),
    PlainSerializer(quantity_str, return_type=str, when_used="always"),
]
NonNegativeMoney = Annotated[
    Decimal,
    Field(ge=0, le=1000000),
    PlainSerializer(money_str, return_type=str, when_used="always"),
]


class APIModel(BaseModel):
    """Base for all API schemas. ``from_attributes`` allows building from ORM rows."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


def contains_nul(value: Any) -> bool:
    """True when ``value`` (a string, or a list/tuple/dict holding strings) has a NUL."""
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, (list, tuple)):
        return any(contains_nul(v) for v in value)
    if isinstance(value, dict):
        return any(contains_nul(k) or contains_nul(v) for k, v in value.items())
    return False


class RequestModel(BaseModel):
    """Base for request bodies: strings are stripped, unknown fields are ignored.

    Strings may not contain NUL (U+0000): PostgreSQL text cannot store it, so it would
    otherwise surface as a database error (500) instead of a 422.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def _reject_nul(cls, value: Any) -> Any:
        if contains_nul(value):
            raise ValueError("must not contain NUL characters")
        return value


class ErrorResponse(APIModel):
    detail: str
