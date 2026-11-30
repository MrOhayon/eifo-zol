"""Mahsani Ashuk (``MAHSANI_ASHUK_NEW_SOURCE``, chain 7290661400001): promotion price
semantics.

Evidence comes from two stores, each with its own PriceFull and PromoFull joined:

* **Store 001** (physical): ``PriceFull…-001-001-20261129-042042`` and
  ``PromoFull…-001-001-20261129-042058``. 4,407 elements, 1,269 PromotionIDs,
  4,382 items.
* **Store 097** (online): ``PriceFull…-003-097-20261129-050358`` and
  ``PromoFull…-003-097-20261129-050409``. 4,897 elements, 1,389 PromotionIDs.

Findings:

* **laibcatalog layout.** Each item is a separate ``<Promotion>`` element that repeats
  the PromotionID. At store 001, 693 IDs repeat. "מאפין אחווה 45 גרם 10ב13 ש"ח"
  (11446325) is one element per barcode, and the employee promotion appears 640 times.
  The parser merges elements by PromotionID.
* **DiscountedPrice is the MinQty total.**
  * MinQty > 1 rows whose description says "N ב-X" with N == MinQty: 3,009 at 001 and
    3,164 at 097 have DP == X. None has DP == X / N. The 7 others at each store have a
    second "Nב" token or a description that disagrees with DP ("גומקס 460מל 2ב16ש"ח"
    has DP 16.60).
  * Example "מאפין אחווה ... 10ב13": MinQty 10, ItemPrice 1.50, DP 13 gives 1.30 per
    unit.
* **DiscountRate uses the laibcatalog formula** (``LAIBCATALOG``, the same software as
  Victory). For MinQty > 1 it fits the bundle reading on only 47 rows at 001 and 35 at
  097. It fits neither reading on 2,749 at 001 and 2,878 at 097. It is trusted only at
  MinQty 1.
* **Employee promotion.** ClubId ``1`` with the description
  "****שטראוס 15% הנחה עובדים" (640 items at 001, 647 at 097). The regulations exclude
  employee promotions from the file, and the parser drops it (open-questions 6 and 9).
  This is also the only coupon promotion at 001.
* **Not priced:**
  * N+M rows with the "הזול מביניהם" wording ("2+1 הזול מביניהם", "3+1 ... מתנה הזול").
  * RewardType 0 rows ("הצגת תעודת זהות").
  * Rows whose DP is above MinQty times ItemPrice, about 60 per store, e.g. "שילוט
    להחלטה" placeholders and "2ב25.90 שוופס" against an ItemPrice of 12.90.
* **ClubID** is a bare code. Values: ``0`` (everyone), ``1`` (the employee promotion
  above, "משלוח לאוצר החיים", and the "W CARD/..." promotions at 097), and ``2``
  ("W CARD/..." credit-card club at 001).
* **"W CARD" promotions with ClubID 0.** Four promotions at 001 (4645727 "W CARD/פרחי
  ברוקולי קפוא", 4645739 "W CARD/מלבי 5ב20ש", 4645763 "*W CARD/ציפס קפוא", 4645807
  "W CARD/סוללות אנרגייזר") and 4645763 at 097 carry ClubID ``0``, while the other 86
  "W CARD" rows carry 1 or 2. W CARD is the chain's credit-card club, so a description
  starting with "W CARD" makes the promotion club-only (``club_description_pattern``).
* **Dates.** Every ``PromotionStartDateTime`` / ``PromotionEndDateTime`` ends in
  ``T00:00:00.000`` (4,407/4,407 at 001, 4,897/4,897 at 097); the other chains publish
  real times. Read literally, 43 promotions at 001 and 353 at 097 had already ended when
  their file was published, so the end date is inclusive. ``PromotionStartHour`` /
  ``PromotionEndHour`` carry the real time on some rows (001: start ``02:00:00`` on
  1,771, end ``07:59:59`` on 25). ``midnight_is_placeholder`` applies both rules.
* **IsGiftItem / MaxQty** hold MinQty-like numbers (``4.4``). IsGiftItem is ignored.
  MaxQty is stored as published.
"""

from __future__ import annotations

from scraper.parsers.chains.base import ChainAdapter, RateFormula

ADAPTER = ChainAdapter(
    chain_code="7290661400001",
    slug="MAHSANI_ASHUK_NEW_SOURCE",
    scraper_class="MahsaniAShukNewSource",
    name_he="מחסני השוק",
    rate_formula=RateFormula.LAIBCATALOG,
    club_description_pattern=r"(?i)^\W*W\s?CARD\b",
    midnight_is_placeholder=True,
)
