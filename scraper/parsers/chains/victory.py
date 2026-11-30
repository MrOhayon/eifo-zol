"""Victory (``VICTORY_NEW_SOURCE``, chain 7290696200003): promotion price semantics.

Evidence: store 009. ``PriceFull7290696200003-001-009-20261129-080546`` was joined with
``PromoFull7290696200003-001-009-20261129-080552``. The promo file has 2,127
``<Promotion>`` elements, 652 distinct PromotionIDs and 2,151 items; every item is sold
at the store.

* **laibcatalog layout.** Each item gets its own ``<Promotion>`` element and the
  PromotionID is repeated. 394 IDs repeat, up to 50 times; "23.90בולגרית מעודנת ...
  פיראוס" (265441) is one element per barcode. The promotion-level fields are
  identical across those elements, so the parser merges them by PromotionID.
* **DiscountedPrice is the MinQty total.**
  * Rows with MinQty > 1 and an "N ב-X" description where N == MinQty: 1,884 have
    DP == X. None has DP == X / N.
  * The other 6 rows disagree with their own description. Example: "2ב12 שימורי תירס"
    has DP 10.00.
  * Example "2ב14.90 שמנת לבישול": MinQty 2, ItemPrice 8.90, DP 14.90, so 7.45 per
    unit.
  * Fixture: "4ב20 מעדן דנונה בר שטראוס": MinQty 4, DP 20, so 5.00 per unit.
* **DiscountRate uses the laibcatalog formula** (``LAIBCATALOG``). For MinQty > 1 it
  fits the bundle reading on only 6 rows and neither reading on 1,761. Example: "2ב14.90
  שמנת" has rate 8.87 = 2.90 / (14.90 + 17.80). The rate is trusted only at MinQty 1.
  It therefore never confirms a bundle and never turns into a PERCENT record for
  MinQty > 1.
* **Weighted rows** use real minimum weights (MinQty 0.2–0.35 kg). Example: "כתף בקר ...
  במשקל זוגלובק" has MinQty 0.2 and DP 25.00, so 125.00/kg against ItemPrice
  140.00/kg.
* **Not priced:**
  * N+M rows: the RewardType 0 buy row plus the DP 0 / rate 100 free row. Examples:
    "1+1גלידת שמנת", "2+1שוקולד בייטס".
  * 6 rows whose DP is above MinQty times ItemPrice ("2ב16טבלאות קליק" against an
    ItemPrice of 7.90).
* **ClubID** is a bare code: ``0`` on 2,119 elements and ``2`` on 8 ("... מקס ויקטורי",
  credit-card club).
* **ItemType** agrees with PriceFull on every item.
"""

from __future__ import annotations

from scraper.parsers.chains.base import ChainAdapter, RateFormula

ADAPTER = ChainAdapter(
    chain_code="7290696200003",
    slug="VICTORY_NEW_SOURCE",
    scraper_class="VictoryNewSource",
    name_he="ויקטורי",
    rate_formula=RateFormula.LAIBCATALOG,
)
