"""Unit tests for app.services.pricing (pure Decimal, no database)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.services.pricing import (
    PromoTerms,
    best_prices,
    best_unit_price,
    bundle_price,
    display_unit_price,
    effective_line,
    is_in_window,
    is_shelf_promo,
    is_valid_promo,
    money,
    promo_line_total,
    promo_unit_price,
    valid_promos,
)

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
YESTERDAY = NOW - timedelta(days=1)
TOMORROW = NOW + timedelta(days=1)


def promo(
    pid: int = 1,
    dp: str | None = "12.00",
    min_qty: str | None = "1",
    **kw: object,
) -> PromoTerms:
    return PromoTerms(
        id=pid,
        discounted_price=None if dp is None else D(dp),
        min_qty=None if min_qty is None else D(min_qty),
        starts_at=kw.pop("starts_at", YESTERDAY),  # type: ignore[arg-type]
        ends_at=kw.pop("ends_at", TOMORROW),  # type: ignore[arg-type]
        **kw,  # type: ignore[arg-type]
    )


def line(list_price: str, qty: str, promos: list[PromoTerms], club: bool = False):
    return effective_line(D(list_price), D(qty), promos, club_allowed=club, at=NOW)


# --- date window -----------------------------------------------------------------------


def test_window_open_bounds() -> None:
    assert is_in_window(promo(starts_at=None, ends_at=None), NOW)


def test_window_expired_and_future() -> None:
    assert not is_in_window(promo(ends_at=NOW - timedelta(seconds=1)), NOW)
    assert not is_in_window(promo(starts_at=NOW + timedelta(seconds=1)), NOW)


def test_window_bounds_inclusive() -> None:
    assert is_in_window(promo(starts_at=NOW, ends_at=NOW), NOW)


def test_window_naive_datetimes_are_utc() -> None:
    p = promo(starts_at=datetime(2026, 11, 29, 11), ends_at=datetime(2026, 11, 29, 13))
    assert is_in_window(p, NOW)
    assert not is_in_window(p, datetime(2026, 11, 29, 14))


def test_expired_promo_not_applied() -> None:
    expired = promo(dp="5.00", ends_at=YESTERDAY - timedelta(hours=1))
    result = line("10.00", "1", [expired])
    assert result.total == D("10.00")
    assert result.promo is None


def test_future_promo_not_applied() -> None:
    future = promo(dp="5.00", starts_at=TOMORROW)
    assert line("10.00", "1", [future]).promo is None


# --- structural guards -----------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"reward_type": 0},
        {"is_gift": True},
        {"dp": "0"},
        {"dp": "-1.00"},
        {"min_qty": "100"},
        {"min_qty": "5990"},
        {"dp": None},  # no price and no rate
        {"dp": None, "discount_rate": D("100")},
        {"dp": None, "discount_rate": D("0")},
        {"max_qty": D("0")},
    ],
)
def test_not_a_shelf_price(kwargs: dict[str, object]) -> None:
    p = promo(**kwargs)  # type: ignore[arg-type]
    assert not is_shelf_promo(p)
    assert line("10.00", "2", [p]).promo is None


@pytest.mark.parametrize("reward_type", [None, 1, 2, 3, 10, 12])
def test_reward_types_other_than_zero_are_priced(reward_type: int | None) -> None:
    assert is_shelf_promo(promo(dp="8.00", reward_type=reward_type))


def test_valid_promos_filters_club_and_dates() -> None:
    public = promo(1)
    club = promo(2, club_only=True)
    old = promo(3, ends_at=YESTERDAY - timedelta(days=1))
    assert valid_promos([public, club, old], at=NOW, club_allowed=False) == [public]
    assert valid_promos([public, club, old], at=NOW, club_allowed=True) == [
        public,
        club,
    ]
    assert not is_valid_promo(club, at=NOW, club_allowed=False)


# --- line totals ------------------------------------------------------------------------


def test_list_price_only() -> None:
    result = line("12.50", "3", [])
    assert result.total == D("37.50")
    assert result.promo is None


def test_contract_example_two_for_24() -> None:
    # "2 ב-24": per unit 12.00, list 12.50, qty 2 -> 24.00 (contract section 5).
    p = promo(dp="12.00", min_qty="2", description="2 ב-24")
    result = line("12.50", "2", [p])
    assert result.total == D("24.00")
    assert result.promo == p


def test_min_qty_two_with_qty_three() -> None:
    # one bundle of 2 at 12.00 each, the third unit at list price 14.90
    p = promo(dp="12.00", min_qty="2")
    result = line("14.90", "3", [p])
    assert result.total == D("38.90")
    assert result.promo == p


def test_min_qty_two_with_qty_one_not_applied() -> None:
    p = promo(dp="12.00", min_qty="2")
    result = line("14.90", "1", [p])
    assert result.total == D("14.90")
    assert result.promo is None
    assert promo_line_total(p, D("14.90"), D("1")) is None


def test_min_qty_two_with_qty_five() -> None:
    p = promo(dp="12.00", min_qty="2")
    assert line("14.90", "5", [p]).total == D("62.90")  # 2 bundles 48 + 14.90


def test_bundle_rounding_recovered_from_description() -> None:
    # "3 ב-10" is stored per unit as 3.33; the bundle must cost exactly 10.00.
    p = promo(dp="3.33", min_qty="3", description="3 ב-10 קוטג'")
    assert bundle_price(p, D("4.90")) == D("10")
    assert line("4.90", "3", [p]).total == D("10.00")
    assert line("4.90", "7", [p]).total == D("24.90")  # 2 bundles + 1 at list
    assert display_unit_price(p, D("4.90")) == D("3.33")


@pytest.mark.parametrize(
    "description",
    ["3ב10", "3 ב 10", "3ב-10", 'מבצע 3 ב- 10 ש"ח'],
)
def test_description_forms(description: str) -> None:
    p = promo(dp="3.33", min_qty="3", description=description)
    assert bundle_price(p, D("4.90")) == D("10")


def test_bundle_without_description_uses_per_unit_times_size() -> None:
    p = promo(dp="3.33", min_qty="3")
    assert line("4.90", "3", [p]).total == D("9.99")


def test_description_that_disagrees_is_ignored() -> None:
    # N matches but X/N is far from the stored per-unit price: trust the stored price.
    p = promo(dp="4.00", min_qty="3", description="3 ב-10")
    assert bundle_price(p, D("4.90")) == D("12.00")


def test_description_with_other_n_is_ignored() -> None:
    p = promo(dp="5.00", min_qty="2", description="1+1 3 ב-10")
    assert bundle_price(p, D("9.00")) == D("10.00")  # 5.00 * 2, not 10 from "3 ב-10"


def test_max_qty_caps_promo_units() -> None:
    # 1 per unit at 5.00 for at most 2 units; 4 bought -> 2*5 + 2*10
    p = promo(dp="5.00", min_qty="1", max_qty=D("2"))
    assert line("10.00", "4", [p]).total == D("30.00")


def test_max_qty_with_bundles() -> None:
    # bundles of 2, max 5 units -> 2 bundles (4 units) at promo, 3 units at list
    p = promo(dp="4.00", min_qty="2", max_qty=D("5"))
    assert line("6.00", "7", [p]).total == D("34.00")  # 4*4 + 3*6


def test_max_qty_below_min_qty_never_applies() -> None:
    p = promo(dp="4.00", min_qty="3", max_qty=D("2"))
    assert line("6.00", "6", [p]).promo is None


def test_any_quantity_sentinel_weighted() -> None:
    # MinQty 0.01 = any quantity: 0.75 kg at 25.90/kg instead of 27.90/kg
    p = promo(dp="25.90", min_qty="0.01")
    assert p.any_quantity
    result = line("27.90", "0.75", [p])
    assert result.total == D("19.43")  # 19.425 rounds half up
    assert result.promo == p


def test_null_min_qty_is_any_quantity() -> None:
    p = promo(dp="8.00", min_qty=None)
    assert line("10.00", "3", [p]).total == D("24.00")


def test_min_qty_zero_is_any_quantity() -> None:
    p = promo(dp="8.00", min_qty="0")
    assert line("10.00", "2", [p]).total == D("16.00")


def test_weighted_min_weight_with_remainder() -> None:
    # Shufersal-like: min 1.5 kg at 15.00/kg; 2 kg -> 1.5 kg at 15 + 0.5 kg at 30
    p = promo(dp="15.00", min_qty="1.5")
    assert line("30.00", "2", [p]).total == D("37.50")


def test_weighted_below_min_weight_not_applied() -> None:
    p = promo(dp="15.00", min_qty="1.5")
    assert line("30.00", "1.2", [p]).promo is None


def test_promo_worse_than_list_loses() -> None:
    p = promo(dp="11.00", min_qty="2")
    result = line("10.00", "2", [p])
    assert result.total == D("20.00")
    assert result.promo is None


def test_tie_with_list_price_reports_no_promo() -> None:
    p = promo(dp="10.00", min_qty="1")
    assert line("10.00", "2", [p]).promo is None


def test_cheapest_of_several_promos_wins() -> None:
    single = promo(1, dp="9.00", min_qty="1")
    bundle = promo(2, dp="7.50", min_qty="2")
    # qty 2: bundle 15.00 < single 18.00
    assert line("10.00", "2", [single, bundle]).promo == bundle
    # qty 3: bundle 15 + 10 = 25 vs single 27 -> bundle
    assert line("10.00", "3", [single, bundle]).total == D("25.00")
    # qty 1: bundle not applicable -> single
    assert line("10.00", "1", [single, bundle]).promo == single


def test_tie_between_promos_prefers_public_then_lower_id() -> None:
    club = promo(1, dp="8.00", club_only=True)
    public = promo(5, dp="8.00")
    assert line("10.00", "1", [club, public], club=True).promo == public
    a, b = promo(9, dp="8.00"), promo(3, dp="8.00")
    assert line("10.00", "1", [a, b]).promo == b


def test_percent_promo_from_discount_rate() -> None:
    p = promo(dp=None, min_qty="1", discount_rate=D("20"))
    assert is_shelf_promo(p)
    assert promo_unit_price(p, D("12.90")) == D("10.32")
    result = line("12.90", "3", [p])
    assert result.total == D("30.96")
    assert result.promo == p
    assert display_unit_price(p, D("12.90")) == D("10.32")


def test_percent_promo_rounds_half_up_per_line() -> None:
    p = promo(dp=None, min_qty="1", discount_rate=D("15"))
    # 9.90 * 0.85 = 8.415 -> 8.42 for one unit, 16.83 for two
    assert line("9.90", "1", [p]).total == D("8.42")
    assert line("9.90", "2", [p]).total == D("16.83")


def test_percent_promo_with_bundle_is_not_priced() -> None:
    # min_qty 2 without a price = "no total price" (1+1 / second at half): never priced.
    p = promo(dp=None, min_qty="2", discount_rate=D("50"))
    assert not is_shelf_promo(p)
    assert promo_unit_price(p, D("10.00")) is None
    result = line("10.00", "3", [p])
    assert result.total == D("30.00")
    assert result.promo is None


def test_percent_promo_any_quantity_sentinel() -> None:
    p = promo(dp=None, min_qty="0.01", discount_rate=D("10"))
    assert line("20.00", "0.5", [p]).total == D("9.00")


def test_discounted_price_wins_over_rate() -> None:
    p = promo(dp="9.00", min_qty="1", discount_rate=D("50"))
    assert promo_unit_price(p, D("10.00")) == D("9.00")


# --- club --------------------------------------------------------------------------------


def test_club_promo_only_when_allowed() -> None:
    club = promo(dp="7.00", club_only=True)
    assert line("10.00", "1", [club], club=False).total == D("10.00")
    result = line("10.00", "1", [club], club=True)
    assert result.total == D("7.00")
    assert result.promo == club


def test_club_vs_public_cheapest_wins() -> None:
    public = promo(1, dp="8.00")
    club = promo(2, dp="7.00", club_only=True)
    assert line("10.00", "2", [public, club], club=False).promo == public
    assert line("10.00", "2", [public, club], club=True).promo == club


# --- best_prices ------------------------------------------------------------------------


def test_best_prices_list_only() -> None:
    assert best_prices(D("12.5"), [], True, at=NOW) == (D("12.50"), None)


def test_best_prices_public_and_club() -> None:
    public = promo(1, dp="10.00", min_qty="2")
    club = promo(2, dp="9.00", club_only=True)
    assert best_prices(D("12.50"), [public, club], True, at=NOW) == (
        D("10.00"),
        D("9.00"),
    )
    assert best_prices(D("12.50"), [public, club], False, at=NOW) == (
        D("10.00"),
        None,
    )


def test_best_prices_club_not_cheaper_is_none() -> None:
    public = promo(1, dp="8.00")
    club = promo(2, dp="9.00", club_only=True)
    assert best_prices(D("12.50"), [public, club], True, at=NOW) == (D("8.00"), None)


def test_best_prices_ignores_invalid() -> None:
    expired = promo(1, dp="1.00", ends_at=YESTERDAY - timedelta(days=1))
    gift = promo(2, dp="0")
    no_promo = promo(3, dp="2.00", reward_type=0)
    assert best_prices(D("12.50"), [expired, gift, no_promo], True, at=NOW) == (
        D("12.50"),
        None,
    )


def test_best_prices_bundle_uses_exact_description_total() -> None:
    p = promo(dp="3.33", min_qty="3", description="3 ב-10")
    assert best_prices(D("4.90"), [p], False, at=NOW) == (D("3.33"), None)


def test_best_prices_promo_above_list_is_ignored() -> None:
    p = promo(dp="15.00")
    assert best_prices(D("12.50"), [p], True, at=NOW) == (D("12.50"), None)


def test_best_unit_price_returns_promo() -> None:
    p = promo(dp="9.00")
    assert best_unit_price(D("10"), [p], club_allowed=False, at=NOW) == (D("9.00"), p)


def test_best_prices_default_now() -> None:
    p = PromoTerms(id=1, discounted_price=D("5.00"), min_qty=D("1"))
    assert best_prices(D("10.00"), [p], False) == (D("5.00"), None)


# --- inputs -----------------------------------------------------------------------------


def test_from_row_mapping_and_object() -> None:
    row = {
        "id": 7,
        "discounted_price": D("12.00"),
        "min_qty": D("2"),
        "discount_rate": None,
        "reward_type": 10,
        "club_only": False,
        "is_gift": False,
        "starts_at": YESTERDAY,
        "ends_at": TOMORROW,
        "description": "2 ב-24",
    }
    p = PromoTerms.from_row(row)
    assert p.id == 7 and p.max_qty is None and p.min_qty == D("2")

    class Obj:
        pass

    obj = Obj()
    for key, value in row.items():
        setattr(obj, key, value)
    assert PromoTerms.from_row(obj) == p


def test_string_inputs_become_decimal() -> None:
    p = PromoTerms(id=1, discounted_price="5.5", min_qty=2)  # type: ignore[arg-type]
    assert p.discounted_price == D("5.5") and p.min_qty == D("2")


def test_float_inputs_rejected() -> None:
    with pytest.raises(TypeError):
        PromoTerms(id=1, discounted_price=5.5)  # type: ignore[arg-type]


def test_money_half_up() -> None:
    assert money(D("0.005")) == D("0.01")
    assert money(D("2.675")) == D("2.68")


def test_from_row_reads_max_qty() -> None:
    row = {
        "id": 8,
        "discounted_price": D("5.00"),
        "min_qty": D("1"),
        "max_qty": D("1"),
        "reward_type": 10,
    }
    p = PromoTerms.from_row(row)
    assert p.max_qty == D("1")
    # The cap reaches pricing: one unit at 5.00, two at list price.
    assert effective_line(
        D("6.00"), D("3"), [p], club_allowed=False, at=NOW
    ).total == D("17.00")


# --- "N ב-X" recovery tolerance (half a cent per unit) -----------------------------------


def test_bundle_recovery_tolerance_rami_levy_mismatch() -> None:
    # Real Rami Levy row: "2ב10." with a stored per-unit price of 5.45 -> 10.90, not 10.00.
    p = promo(dp="5.45", min_qty="2", description="מימונס סוכריות 2ב10.")
    assert bundle_price(p, D("6.90")) == D("10.90")


def test_bundle_recovery_tolerance_shufersal_deposit() -> None:
    # Real Shufersal wine row: "2ב79.40" stored as 40.00 per unit (deposit included).
    p = promo(dp="40.00", min_qty="2", description="יין 2ב79.40 פקדון")
    assert bundle_price(p, D("49.90")) == D("80.00")


def test_bundle_recovery_four_decimal_unit() -> None:
    p = promo(dp="3.3333", min_qty="3", description="3 ב-10")
    assert bundle_price(p, D("4.00")) == D("10")


@pytest.mark.parametrize(
    ("dp", "expected"),
    [
        ("5.005", D("10")),  # exactly half a cent off: recovered
        ("5.006", D("10.012")),  # 0.006 off: description ignored
        ("4.994", D("9.988")),  # 0.006 off the other way
    ],
)
def test_bundle_recovery_boundary(dp: str, expected: D) -> None:
    p = promo(dp=dp, min_qty="2", description="2 ב-10")
    assert bundle_price(p, D("6.00")) == expected


def test_weighted_promo_prices_the_whole_weight() -> None:
    """promo-3: a per-kg promo is not a bundle of min_qty kg."""

    def kg(list_price: str, qty: str, p: PromoTerms) -> D:
        return effective_line(
            D(list_price), D(qty), [p], club_allowed=False, at=NOW, weighted=True
        ).total

    chicken = promo(dp="55.00", min_qty="1.5")  # "2 ק"ג ב-110", from 1.5 kg
    assert kg("64.90", "2", chicken) == D("110.00")
    assert kg("64.90", "1", chicken) == D("64.90")  # below min_qty: list price
    avocado = promo(dp="5.90", min_qty="1", max_qty="3.4")  # "5.90 עד 3 ק"ג"
    assert kg("7.90", "1.5", avocado) == D("8.85")
    assert kg("7.90", "4", avocado) == D("24.80")
    # Unit items keep whole bundles.
    assert line("64.90", "2", [chicken]).total == D("114.95")


def test_weighted_any_quantity_promo_applies_below_one_kg() -> None:
    """A MinQty 0.01 promo on a weighed product (Rami "אבוקדו ב4.9 מוגבל ל3") prices
    0.5 kg at the promo price per kg; a real minimum (1.5 kg) still needs the weight."""
    avocado = promo(dp="4.90", min_qty="0.010", max_qty="3")
    assert promo_line_total(avocado, D("5.70"), D("0.5"), weighted=True) == D("2.450")
    total = effective_line(
        D("5.70"), D("0.5"), [avocado], club_allowed=False, at=NOW, weighted=True
    ).total
    assert total == D("2.45")
    chicken = promo(dp="55.00", min_qty="1.5")
    assert promo_line_total(chicken, D("64.90"), D("0.5"), weighted=True) is None
