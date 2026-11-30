"""Yohananof (``YOHANANOF``, chain 7290803800003): how its promotion files encode prices.

Evidence, current layout: store 001. ``PriceFull7290803800003-000-001-20261129-004032``
was joined with ``PromoFull7290803800003-000-001-20261129-004032``, which has 1,382
promotions and 4,266 items.

* **DiscountedPrice is the MinQty total.**
  * Description check: 38 rows have MinQty > 1 and an "N ב-X" with N == MinQty. All 38
    have DP == X; none has DP == X / N.
    Example: "חצי באגט 4ב12.50", with MinQty 4, ItemPrice 3.90 and DP 12.50, gives
    3.125 per unit.
  * Rate check: for MinQty > 1, the rate matches the bundle reading on all 177 rows.
* **Weighted rows** use real minimum weights.
  * "שוקיים מקוצר 2 קג ב60": MinQty 1.90, DP 57.00, so 30.00/kg.
  * "אמנון טרי שלם 3קג ב100": MinQty 2.80, DP 93.32, so 33.33/kg.
  * MinQty 0.01 is the "any quantity" sentinel, on 48 rows.
* **Exception: "טחון בקר טרי פרימיום 2ק ב110עד4ק".** MinQty is 1.90, ItemPrice 64.90,
  DP 55.00 and rate 15. Here DP is the per-kg price: the rate matches the per-unit
  reading. This is the data-notes 5.2 rule-2 row, and it is not priced.
* **ItemType disagrees between the files.** 102 weighted meat and fish codes are typed
  1 in PromoFull but 0 in PriceFull; one is 406169 "שוקיים מקוצר". The PriceFull key
  (``int:7290803800003:<code>``) wins.
* **Employee promotions** are dropped (open-questions 6). There are 12 promotions with
  ClubID "1 - מועדון עובדים", described as "מבצע מועדון ...". The other ClubID value,
  "0 - כלל הלקוחות", means the promotion is open to everyone.
* **Not priced:**
  * "1+3 חינם הזול מביניהם" and "השני ב 50%" rows.
  * Coupons (44 items).
  * 51 rows with DP above MinQty × ItemPrice, e.g. "מכשיר סודה סטרים", DP 279 against
    ItemPrice 249.

Legacy layout (``XmlDocVersion`` 19): only the stale ``PromoFull0000000000000-*`` files
use it. The runner skips those, but the parser reads them. Evidence is
``PromoFull0000000000000-00-1-202411010501`` (store 033, 973 promotions). It has no
PriceFull from the same store, so these checks are internal to the file.

* **Fields sit on the Promotion**: RewardType, MinQty, DiscountedPrice, DiscountRate.
  Items are ``PromotionItems/Item``, and clubs are ``Clubs/ClubId``.
* **Non-weighted (``IsWeightedPromo`` 0): DiscountedPrice is the MinQty total.**
  ``DiscountedPricePerMida`` equals DP / MinQty on all 662 rows with MinQty ≠ 1.
  Example: "מקלות תירס", MinQty 3.00, DP 12.00, PerMida 4.00, gives 4.00 per unit.
* **Weighted (``IsWeightedPromo`` 1): DiscountedPrice is per kg.** On all 112 such
  rows, ``DiscountedPricePerMida`` equals DP × MinQty. Example: "שוקיים מקוצר 2 קג ב-60",
  MinQty 1.90, DP 30.00, PerMida 57.00. This sets ``legacy_weighted_price_per_kg``.
* **DiscountRate is in hundredths of a percent** (``10000`` = 100%), as Schedule 3 says.
  It is divided by ``legacy_rate_divisor`` (100). Example: "קיזוז אריזה ג.עופר", rate
  333 and no DP, gives 3.33% off the list price (PERCENT).
* **ClubId** values are ``0`` and ``5``. ``5`` appears on "קופון מועדון חרוזית בית
  השיטה", which is a club and a coupon.
"""

from __future__ import annotations

from decimal import Decimal

from scraper.parsers.chains.base import ChainAdapter, RateFormula

ADAPTER = ChainAdapter(
    chain_code="7290803800003",
    slug="YOHANANOF",
    scraper_class="Yohananof",
    name_he="מ. יוחננוף ובניו",
    rate_formula=RateFormula.BUNDLE_PERCENT,
    legacy_rate_divisor=Decimal(100),
    legacy_weighted_price_per_kg=True,
)
