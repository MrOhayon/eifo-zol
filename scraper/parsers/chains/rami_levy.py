"""Rami Levy (``RAMI_LEVY``, chain 7290058140886): promotion price semantics.

Evidence: store 001, ``PriceFull7290058140886-001-001-20261129-001017`` joined with
``PromoFull7290058140886-001-001-20261129-001129`` (2,762 promotions, 14,213 items;
5,130 items are not sold at store 001 and are dropped).

* **DiscountedPrice is the MinQty total.**
  * Rows with MinQty > 1 and an "N ב-X" description with N == MinQty: 4,557 have
    DP == X, none has DP == X / N.
  * 4 rows are deposit or "כולל" totals.
  * 1 row has a truncated description ("2ב10." with DP 10.90).
  * Example: "אוכמניות 2ב 24": MinQty 2, ItemPrice 14.90, DP 24.00, rate 19.46 ->
    12.00 per unit. In the fixture: "וופל קראנץ ... 4ב10": MinQty 4, DP 10.00 -> 2.50.
* **DiscountRate is a plain percent of the bundle** (``BUNDLE_PERCENT``). For
  MinQty > 1: 3,002 rows match the bundle reading, 1 the per-unit reading
  ("גולון טווינס השני בחצי", DP = the second unit's price, not priced), and 231 neither.
* **MinQty 0.010** is the "any quantity" sentinel. It appears on 252 weighted rows,
  where DP is the per-kg price ("עוף שלם טרי מחפוד ב25.90", ItemPrice 27.90, DP 25.90),
  and on 3,474 coupon rows.
* **Basket thresholds and limits.** 139 groups carry ``MinPurchaseAmount`` 75-100
  ("... מעל 75 מו3"), often on the RewardType 0 group only; such promotions are not
  priced (see :mod:`scraper.parsers.promos`). "מו<N>" is ``RedemptionLimit`` (bundles per
  customer): "רד בול 250 מ ל 4ב10 מעל 75 מו8" has RL 2 and MinQty 4.
* **Not priced:**
  * Coupons: 330 promotions, e.g. "קופון פיצוי לקוח 20שח מוצרי שסטוביץ" with 666 items.
  * MinQty 5990 ("קנה ב-59.90 ש"ח ... קבל כוסות מתנה", a basket threshold).
  * "השני בחצי" / "הזול מבניהם" rows.
  * N+M rows (RewardType 0 buy rows, DP 0 free rows).
  * Rows with ItemCode ``0000000000000`` (e.g. "ממרח נוטלה ... מעל 75").
* **ItemType** is 1 on every item, in both files, so keys always agree.
* **ClubID** is ``0`` on 2,752 promotions. The other 10 are compound expressions such as
  ``((2=מועדון לקוחות אשראי))&(3=תווי זיכוי מימוש|3=מולטיפס תו רמי לוי|3=עיגול אגורות)``.
  Every code is read, and any non-zero code makes the promotion club-only.
"""

from __future__ import annotations

from scraper.parsers.chains.base import ChainAdapter, RateFormula

ADAPTER = ChainAdapter(
    chain_code="7290058140886",
    slug="RAMI_LEVY",
    scraper_class="RamiLevy",
    name_he="רמי לוי שיווק השקמה",
    rate_formula=RateFormula.BUNDLE_PERCENT,
)
