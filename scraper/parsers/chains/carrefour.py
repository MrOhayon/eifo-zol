"""Carrefour / Yeinot Bitan (``YAYNO_BITAN_AND_CARREFOUR``, chain 7290055700007): promotion
price semantics.

Evidence: store 002, ``PriceFull7290055700007-001-002-20261129-130547`` joined with
``PromoFull7290055700007-001-002-20261129-130715`` (1,634 promotions, 8,876 items;
6,380 items are not sold at store 002 and are dropped).

* **DiscountedPrice is the MinQty total.**
  * Carrefour descriptions carry no "N ב-X", so the evidence is the rate. For
    MinQty > 1, DiscountRate matches the bundle reading
    ``1 - DP / (MinQty * ItemPrice)`` on 972 rows, the per-unit reading on none, and
    neither on 65.
  * Example: "חומוס גדול 500 גרם" (club ``(2=מועדון קרפור אשראי|2=מועדון אפליקציה)``):
    MinQty 3, ItemPrice 13.90, DP 12.00, rate 71.22 = 1 - 12/41.70. The price is 4.00
    per unit, even though DP is below the single-unit price.
* **DiscountRate is a plain percent** (``BUNDLE_PERCENT``). Percent promotions
  ("מגוון סירים ב 60%", "מגוון כלי מטבח ... ב 60%") carry a per-item DP. 296 items
  collapse into six PERCENT records.
* **MinQty 0.010** is the "any quantity" sentinel on 109 weighted rows. MinQty is empty
  on the RewardType 12 rows.
* **Not priced:**
  * Coupons (271 items).
  * RewardType 12 "גימלאי 50 ש ח מתנה לחג 2026" (468 items, no price).
  * MinQty 10000 ("ביטול תוספת הובלה מיוחדת").
* **ClubID:**
  * ``0`` on 1,542 promotions.
  * ``(2=..|2=..)`` on 51 and ``2=מועדון קרפור אשראי`` on 27; both are club-only.
  * ``(0=מועדון קרפור אשראי|0=מועדון אפליקציה)`` on 14. This is code 0, so it is public
    (open-questions 7). Fixture example: "אפלקציה מרק עוף אמיתי אסם 400 גרם".
* **Brands.** The online stores of all three brands (Carrefour, Yeinot Bitan, Quik)
  publish under this chain code (data-notes 3).
"""

from __future__ import annotations

from scraper.parsers.chains.base import ChainAdapter, RateFormula

ADAPTER = ChainAdapter(
    chain_code="7290055700007",
    slug="YAYNO_BITAN_AND_CARREFOUR",
    scraper_class="YaynotBitanAndCarrefour",
    name_he="קרפור",
    rate_formula=RateFormula.BUNDLE_PERCENT,
)
