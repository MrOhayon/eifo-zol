"""Shufersal (``SHUFERSAL``, chain 7290027600007): promotion price semantics.

Evidence: store 036, ``PriceFull7290027600007-001-036-20261129-030000`` joined with the
same store's ``PromoFull7290027600007-001-036-20261129-030000`` (1,126 promotions,
6,695 items).

* **DiscountedPrice is the MinQty total.** Of the rows with MinQty > 1 whose description
  carries "N ב-X" with N == MinQty, 1,549 have DP == X (the total) and none has
  DP == X / N (per unit). The other 182 are bottle-deposit promotions where DP includes
  the deposit, e.g. "2ב79.40 פקדון בלו ווין" with DP 80.00. Example: "2ב18 קמח חיטה":
  MinQty 2, ItemPrice 13.90, DP 18.00 -> 9.00 per unit.
* **DiscountRate is a plain percent of the bundle** (``BUNDLE_PERCENT``). For
  MinQty > 1 it matches ``1 - DP / (MinQty * ItemPrice)`` within one point on 177
  rows, the per-unit reading on none, and neither on 18. Weighted example: "ב- 2 ב 30
  שח פילה אמנון", MinQty 1.50, DP 22.50, rate 54.
* **Weighted rows.** MinQty 0.01 (202 rows) is the "any quantity" sentinel and DP is
  the per-kg price. Four "קטיף 4.90" rows have MinQty 0.10 with the per-kg price in DP:
  "קטיף 4.90 פלפל אדום" has DP 4.90, ItemPrice 10.90/kg and rate 55 = 1 - 4.90/10.90.
  The parser prices these at 4.90/kg (see the above-list rule in
  :mod:`scraper.parsers.promos`).
* **Percent promotions** carry a per-item DP. Examples: "תו זהב 5% הנחה מותג שופרסל",
  where DP = ItemPrice * 0.95 rounded to the agora, and 896 items that collapse into
  four PERCENT records.
* **ItemType.** 25 promo codes are typed differently from PriceFull (23 typed 0 in
  the promo and 1 in the price file, 2 the other way). The price file's key wins.
* **Not priced:**
  * Coupon promotions (``AdditionalIsCoupon`` 1): 113 promotions, 3,041 items, e.g.
    "20ש - קופון ח"ע אסם סדרת 91115".
  * RewardType 12 "SBOX מבצע כרטיס אשראי" (club ``2 - מועדון אשראי של הקמעונאי``,
    open-questions 8). Both of its groups also carry ``MinPurchaseAmount`` 100.00, so its
    RewardType 10 rows are not priced either.
  * Basket-threshold promotions ("3ב100 חיתולי פמפרס ... -מות75", MinPurchaseAmount
    75.00, ``RedemptionLimit`` 2).
* **"תו זהב 5% הנחה מותג שופרסל"** (3246581, 3264200) is priced as a public percent
  promotion: ClubID ``0 - כלל הלקוחות``, RewardType 2, no restriction in the file. A
  reviewer suspects it needs payment with the "תו הזהב" voucher; that is not in the data
  and is an open question for the owner.
  * Coupon rows with ItemType empty and ItemCode ``0000000000000`` (263 items), which
    are skipped as invalid.
* **ClubID** has the form ``N - <label>``: ``0 - כלל הלקוחות`` on 1,125 promotions and
  ``2 - מועדון אשראי של הקמעונאי`` on 1.
"""

from __future__ import annotations

from scraper.parsers.chains.base import ChainAdapter, RateFormula

ADAPTER = ChainAdapter(
    chain_code="7290027600007",
    slug="SHUFERSAL",
    scraper_class="Shufersal",
    name_he="שופרסל",
    rate_formula=RateFormula.BUNDLE_PERCENT,
)
