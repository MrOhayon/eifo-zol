"""Free-text basket items: which product each store would sell for ``q`` (``POST /v1/basket``).

A family list says "בשר טחון" or "עגבניות", not a barcode. For every ``q`` item and every
store in range this module picks one product (docs/contracts.md section 5):

Matching (name only, whole words)
---------------------------------
``q`` is normalized like search (whitespace collapsed) and split into tokens. A size in
``q`` ("80 גרם", "1 ליטר", "4ל", "1.5") is not matched against the name: it becomes a
:class:`SizeHint` that picks the pack (see below), so "במבה 80 גרם" finds "במבה חטיף
בוטנים" sold as 80 g. A product matches when every other token occurs in ``name_he`` as
a whole word: the characters around it are not letters or digits (``[0-9A-Za-zא-ת]``; after
a word's last letter a digit is a boundary too: "במים4*160ג"), so
"חלב" never matches "חלבון" and "פרגיות" never matches "לפרגיות" (an all-digit token only
needs non-digits around it: "שלב 3" matches "מידה3"). Hebrew tokens also match their
regular singular / plural / construct forms and the plene spelling (:func:`word_forms`;
"תפוחי אדמה" finds "תפוח אדמה"); a pack word ("שישית") matches every spelling of the same
count and an "6*330" count (:data:`PACK_WORDS`); a few words match their synonyms
(:data:`TOKEN_SYNONYMS`: "שלב" / "מידה", "חיתולים" / "טיטולים"). Buckets, best first:

0. the name is the phrase,
1. the name starts with the phrase,
2. the name starts with the first token (and has every token),
3. the name contains the phrase,
4. the name contains every token.

"Starts with" looks past a leading pack count ("12 ביצי משק L"). A name with an
:data:`EXCLUDED_WORDS` word that ``q`` lacks never matches (plant-based "בשר טחון ביונד",
"סטייק צ'יפס", "סטייק דג", "פרגית ממולא", lamp oil "שמן זית למאור"), nor does "תפוח
אדמה" for apples (:data:`COMPOUND_EXCLUDES`), nor a body-care name ("חלב פנים", "מים
מיסלריים") for a ``q`` that names no care product (:data:`CARE_WORDS`). A name with a :data:`DEMOTED_WORDS` word that ``q`` lacks
("במילוי", "בטעם", "ללא", "מתובל", "דייט", "קידס", ...) is a variant: it ranks after every
plain match; for red-meat queries poultry is demoted too ("בשר טחון" is beef). Unless
``q`` names a pack ("שישית"), multi-packs ("6*1.5", "רביעייה", "מארז") are variants too.

There is no fuzzy arm and no manufacturer arm (unlike ``GET /v1/search``): a substitute
must name the thing that was asked for. Tokens with Latin letters match case-insensitively.
Each token is first checked with plain ``LIKE '%tok%'`` so the ``products_name_trgm`` GIN
index serves the scan; the word-boundary regex rechecks only those rows. Word boundaries
are spelled out as a character class instead of ``\\m``/``\\M``, whose idea of a letter
depends on the database locale.

Pack sizes are compared in grams / millilitres / units / metres; a weighed product (price
per kg) counts as a 1000 g pack, so a 1 kg pack of minced beef and the weighed one compare
as the same size.

Choice per store
----------------
* Reference product: among matching products sold in the reference area (the caller's
  ``ref_store_ids``, a radius of at least 25 km, so a store's product does not change
  with the radius alone; ItemType 0 codes only at their own chain; for a multi-word ``q``
  only buckets 0-3): the best tier (bucket 0, then buckets 1-2 alike, then 3, 4; a bucket
  0 name sold at fewer than half the stores of the most widely sold match counts as
  tier 1), plain before variant, closest to the size hint (when there is one; a volume
  amount prefers a bottle of that size sold at half as many stores as the widest),
  widely sold (at >= 4/5 of the stores of the most widely sold one, counting every
  product of the same normalized name and size together, so per-chain produce codes
  named "בצל יבש" add up), the most common unit dimension, the most stores, then the
  cheapest median
  shelf price among those whose price per kg / litre / unit is within
  :data:`UNIT_PRICE_BAND` of the lowest (the plain item in a regular pack: white sugar, an
  80 g במבה), then store count, name and barcode.
* A store that sells the reference gets it (``match = "exact"``).
* Otherwise the store's own best matching product (``match = "similar"``): plain before
  variant, then bucket (buckets 1 and 2 rank alike; nothing worse than bucket 2 unless the
  reference itself is), then pack size closest to the size hint, else to the reference
  (``|ln(size / target)|`` rounded to 0.1; a different or unknown unit ranks last), then
  lowest effective price for the requested quantity. SQL keeps the ``MAX_TIES`` cheapest
  (by list price) of the best bucket and size per store; the caller prices those with
  promotions and picks the cheapest.
* A ``q`` with a pack word ("שישית מירינדה") is also matched without it, as single units:
  a store without a six-pack gets 6 x "מירינדה 1.5 ליטר" (``similar``, qty factor 6). A
  ``q`` with a known other name (:data:`PHRASE_SYNONYMS`: "סבון כלים" -> "נוזל כלים") fills
  the stores that have no match under its own name the same way. Both also replace a
  store's match that is only a variant when the alternative finds a plain product
  ("קולה" -> "קוקה-קולה בקבוק 1.5", not "קולה זירו").
* Round 3 refinements: an amount ("500 גרם" of salmon) first prefers products that fit
  it in at most :data:`MAX_AMOUNT_PACKS` packs (a weighed fillet over five 100 g packs;
  for a weight, a weighed product may come from bucket 3); a substitute priced per g /
  ml / unit above :data:`PRICEY_FACTOR` times the store's median for the item ranks
  after the others of its tier; "קולה" is matched as "קוקה קולה" first
  (:func:`preferred_query`); rows under :data:`MIN_ITEM_PRICE` and coupons
  (:data:`NON_PRODUCT_WORDS`) are never candidates.
* Round 3, cycle 2: another chain's spelling (``products.alt_names``) with every word of
  ``q`` matches in bucket 3 (the phrase) or 4, after names that have the words, and
  never hides a synonym's name match; a flavour only such a spelling names ("טעם
  תפוח") is a variant. A size written in ``q`` ("מים מינרלים 1.5 ליטר") ranks
  substitutes of that size first, may take them from bucket 3, and counts a pack of k
  such bottles as that size when the amount fills it (:func:`_pack_fit_sql`). A bottle
  word before a drink is dropped (:func:`without_containers`).
* No matching product at the store: the item is missing there.
* A multi-word ``q`` that matches at no store at all retries once without one word
  (:func:`reduced_queries`: pack words first, then numbers, then words from the last;
  never a size word or the number after it, never down to generic words only):
  "דוריטוס סגול" -> "דוריטוס". Those lines are always ``similar``.

Every candidate carries the target size (the size hint, else the reference's size) so
the caller can price a substitute in a different pack size for the same amount.

Query plan: one SQL statement per :data:`MAX_BLOCKS` ``q`` items (a ``UNION ALL`` of one
block per item, each with its own materialized CTEs) over the literal ``store_id = ANY(:ids)`` array of the
stores in range.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.text import MAX_TOKENS, like_escape, normalize_query

MAX_TIES = 5
"""Candidates per (item, store) handed to promotion pricing when bucket and size tie."""
MAX_BLOCKS = 25
"""Items per SQL statement: planning time grows faster than linearly with the number of
CTE blocks (200 items x 8 fallbacks in one statement took over a minute)."""

WORD_CLASS = "0-9A-Za-zא-ת"
_WORD_CHAR = re.compile(f"[{WORD_CLASS}]")
_DIGITS = re.compile("[0-9]+")
_LATIN = re.compile("[A-Za-z]")
_LETTER = re.compile("[A-Za-zא-ת]")
_REGEX_SPECIAL = re.compile(r"([\\.^$|?*+()\[\]{}])")

# Pack size in a common base unit per dimension (grams, millilitres, units, metres). A
# weighed product is priced per kg: it counts as a 1000 g pack.
_DIM_SQL = """
    CASE
        WHEN p.is_weighted THEN 'm'
        WHEN p.unit_type IN ('גרם', 'קילוגרם') THEN 'm'
        WHEN p.unit_type IN ('מיליליטר', 'ליטר') THEN 'v'
        WHEN p.unit_type = 'יחידות' THEN 'u'
        WHEN p.unit_type = 'מטרים' THEN 'l'
    END
"""
_SIZE_SQL = """
    CASE WHEN p.is_weighted THEN 1000
         ELSE p.unit_qty * CASE WHEN p.unit_type IN ('קילוגרם', 'ליטר') THEN 1000 ELSE 1 END
    END
"""
_NORM_SQL = f"lower(btrim(regexp_replace(p.name_he, '[^{WORD_CLASS}%]+', ' ', 'g')))"
"""A name without punctuation ("עגבניה." = "עגבניה"): per-chain codes of one product."""
UNKNOWN_SIZE_DISTANCE = 99
SIMILAR_MAX_BUCKET = 2
"""A substitute may come from a worse bucket than the reference only down to this one
(the name starts with the first word of ``q`` and has every word): "ביצים 12 יח גדול L"
stands in for "ביצים L", "בשר בקר טחון" for "בשר טחון", but "גומי בננות" never for
"בננה"."""
KIND_MAX_BUCKET = 4
"""A multi-word ``q`` that names its kind (:data:`KIND_WORDS`: "שמן תינוקות", "נוזל
כביסה") takes a substitute with every word in any order: care and cleaning names lead
with the brand ("גונסון בייבי שמן", "כביסכל נוזל כביסה")."""
WEIGHED_MAX_BUCKET = 3
"""For a weight amount, a weighed product with the phrase anywhere in its name ("פילה
סלמון טרי" for 500 g of "סלמון") may stand in although its bucket is worse than
:data:`SIMILAR_MAX_BUCKET`."""
MULTI_WORD_REF_MAX_BUCKET = 3
"""A multi-word ``q`` takes its reference only from names that have the words in order:
"נייר כסף" is never "מנשפי נייר זהב-כסף"."""
WIDE_NUM, WIDE_DEN = 4, 5
"""A reference candidate is "widely sold" at >= 4/5 of the store count of the most widely
sold candidate of its tier."""
UNIT_PRICE_BAND = 1.5
AMOUNT_CLOSE = 0.1
"""A pack within this ``|ln(size / amount)|`` of the amount asked for fits it."""
MAX_AMOUNT_PACKS = 4
"""An amount ("500 גרם" of salmon) prefers products that need at most this many packs
(or are at most this many times bigger): a weighed fillet over five 100 g smoked packs."""
REF_PRICEY_FACTOR = 2.0
"""A weighed substitute whose price per kg is above this many times the reference's
(its median shelf price over its size) ranks after every other plain substitute of the
store, whatever its bucket: "סלמון הילטון" at 225 per kg never stands in for a salmon
fillet weighed at 70."""
PRICEY_FACTOR = 2.0
"""A substitute whose price per g / ml / unit is above this many times the store's median
for the item ranks after the others of its tier: a ₪52.90 220 g premium jar never stands
in for a can of tuna where the store sells cans."""
"""The reference is the cheapest shelf price among candidates whose price per kg / litre /
unit is within this factor of the lowest one: the plain item ("סוכר לבן", not "סוכר
גולדן") in a regular pack (an 80 g במבה, not the 300 g family bag)."""


def regex_escape(value: str) -> str:
    """Escape PostgreSQL ARE metacharacters (outside a bracket expression)."""
    return _REGEX_SPECIAL.sub(r"\\\1", value)


_TO_FINAL = {"כ": "ך", "מ": "ם", "נ": "ן", "פ": "ף", "צ": "ץ"}
_FROM_FINAL = {v: k for k, v in _TO_FINAL.items()}
_HEBREW_WORD = re.compile("[א-ת]+")
MIN_INFLECT_LEN = 4
"""Shortest Hebrew token that gets singular/plural forms (shorter words collide)."""
MIN_STEM_LEN = 3


IRREGULAR_FORMS = {"ביצה": ("ביצה", "ביצים", "ביצי")}
"""Words whose plural is irregular: one "ביצה" is from a carton of "ביצים", never the
"ביצות עלומות" the regular "ה" -> "ות" rule would find."""


def _final(word: str) -> str:
    return word[:-1] + _TO_FINAL.get(word[-1], word[-1])


def _non_final(word: str) -> str:
    return word[:-1] + _FROM_FINAL.get(word[-1], word[-1])


def word_forms(token: str, *, construct: bool = False) -> tuple[str, ...]:
    """``token`` plus its regular Hebrew singular/plural forms, token first.

    Chains name fresh goods in the singular ("עגבניה", "בננה") while lists say
    "עגבניות", "בננות"; packs say "מלפפונים" where a list says "מלפפון". Only the regular
    suffixes are folded: ים <-> (none), ות <-> ה / ית, plus the plene spelling יה <-> ייה.
    ``construct``: the token is followed by another word, so a final "י" may be the
    construct plural ("תפוחי אדמה" -> "תפוח", "תפוחים"); not for a last word, where
    "ביסלי" or "טבעי" would grow junk stems. Each form still has to be a whole word of the
    product name.
    """
    if token in IRREGULAR_FORMS:
        return IRREGULAR_FORMS[token]
    forms = [token]
    if len(token) >= MIN_INFLECT_LEN and _HEBREW_WORD.fullmatch(token):
        if token.endswith("ים"):
            # A 2-letter stem is usually another word ("עלים" -> "על").
            if len(token) - 2 >= MIN_STEM_LEN:
                # Singular and construct forms: "ביצים" -> "ביץ", "ביצי" ("12 ביצי משק").
                forms += [_final(token[:-2]), token[:-1]]
        elif token.endswith("ות"):
            stem = token[:-2]
            forms += [stem + "ה", stem + "ת"]
        elif token.endswith("ית"):
            forms.append(token[:-1] + "ות")
        elif token.endswith("ה"):
            forms.append(token[:-1] + "ות")
        elif construct and token.endswith("י") and not token.endswith("יי"):
            stem = token[:-1]
            forms += [_final(stem), stem + "ים"]
        else:
            forms.append(_non_final(token) + "ים")
        # Plene spelling: chains write both "עגבניה" and "עגבנייה".
        for form in list(forms):
            if form.endswith("ייה"):
                forms.append(form[:-3] + "יה")
            elif form.endswith("יה") and len(form) >= MIN_INFLECT_LEN:
                forms.append(form[:-2] + "ייה")
    return tuple(dict.fromkeys(forms))


def _left(fragment: str) -> str:
    """Left boundary of a fragment: before a letter a digit is a boundary too (chains
    glue a count to the word: "42טיטולים פרימיום שלב 3")."""
    if _DIGITS.fullmatch(fragment):
        return "(^|[^0-9.])"
    if _LETTER.match(fragment[0]):
        return "(^|[^A-Za-zא-ת])"
    return f"(^|[^{WORD_CLASS}])" if _WORD_CHAR.match(fragment[0]) else ""


def _right(fragment: str) -> str:
    """Right boundary of a fragment: after a letter a digit is a boundary too (chains
    glue the size to the word: "טונה סטארקיסט במים4*160ג")."""
    if _DIGITS.fullmatch(fragment):
        return "($|[^0-9.])"
    if _LETTER.match(fragment[-1]):
        return "($|[^A-Za-zא-ת])"
    return f"($|[^{WORD_CLASS}])" if _WORD_CHAR.match(fragment[-1]) else ""


def _alternatives(forms: tuple[str, ...]) -> str:
    if len(forms) == 1:
        return regex_escape(forms[0])
    return "(?:" + "|".join(regex_escape(f) for f in forms) + ")"


def _common_prefix(forms: tuple[str, ...]) -> str:
    prefix = forms[0]
    for form in forms[1:]:
        while not form.startswith(prefix):
            prefix = prefix[:-1]
    return prefix


NON_PRODUCT_WORDS = (
    "קופון",
    "קופונים",
    "שובר",
    "שוברים",
    "תלוש",
    "תלושים",
    "משלוח",
    "משלוחים",
)
"""Not a product at all: coupons, vouchers and delivery fees filed as items ("קופון
ספרייט שישייה ב19.99ש" at 0.10, "דמי משלוח - אתר אינט"). Search drops them too."""

EXCLUDED_WORDS = (
    # Stand-ins for the real thing: plant-based or imitation products.
    "ביונד",
    "צמחי",
    "צמחית",
    "צמחיים",
    "הצומח",
    "מהצומח",
    "טבעוני",
    "טבעונית",
    "תחליף",
    "כמו",
    # Another product that shares the word: "סטייק צ'יפס" (fries), "סטייק דג" (fish).
    "ציפס",
    "צ'יפס",
    "צ׳יפס",
    "דג",
    "דגים",
    "טונה",
    "סלמון",
    # A prepared dish, not the raw item ("פרגית ממולא").
    "ממולא",
    "ממולאת",
    "ממולאים",
    "ממולאות",
    # Not food: "תפוח מחזק ציפורניים".
    "ציפורניים",
    # Lamp and candle oil, not cooking oil ("שמן זית למאור", "להדלקת נרות").
    "למאור",
    "להדלקה",
    "להדלקת",
    "הדלקה",
    "נרות",
    "נר",
    "פתיל",
    "פתילים",
    "פתילות",
    "פרפין",
    "פראפין",
    # A hot-water bottle is no water ("בקבוק מים חמים").
    "חמים",
    *NON_PRODUCT_WORDS,
)
"""A product whose name has one of these words is never a match, unless ``q`` has it."""
MIN_ITEM_PRICE = Decimal("0.50")
"""A shelf price below this is a coupon, a deposit or a bag, never the item asked for
(a weighed product is priced per kg, so it is never this cheap)."""

CARE_WORDS = (
    "פנים",
    "לפנים",
    "גוף",
    "לגוף",
    "משזף",
    "שיזוף",
    "מיסלר",
    "מיסלרי",
    "מיסלרים",
    "מיסלריים",
    "מיסרלי",
    "מיסלארי",
    "מיסלאריים",
    "שיער",
    "לשיער",
    "לעור",
    "שפתיים",
    "לשפתיים",
    "שיניים",
    "לשיניים",
    "רחצה",
    "אמבט",
    "איפור",
    "תחליב",
    "סרום",
    "מסכה",
    "מסכת",
    "קיק",
    "ארגן",
)
"""Body-care and cosmetic words ("חלב פנים", "מים מיסלריים", "שמן שיזוף"): a name with
one is never a match for a ``q`` that has none of them nor a :data:`CARE_QUERY_WORDS`
word, so a drugstore never prices face milk for "חלב" or micellar water for "מים".
Not "סבון", "שמפו" or "מרכך": they also name cleaning products ("מרכך כביסה", "סבון
ניקוי לאסלה")."""
CARE_QUERY_WORDS = frozenset(
    {
        "קרם",
        "שמפו",
        "מרכך",
        "סבון",
        "ג'ל",
        "גל",
        "דאודורנט",
        "לוסיון",
        "טיפוח",
        "קוסמטיקה",
        "בושם",
        "ידיים",
        "גילוח",
        "פדים",
        "ספוגיות",
        "טונר",
        "לק",
        "פה",
        "מברשת",
        "משחה",
        "משחת",
    }
)
"""Words of a care ``q`` ("קרם ידיים") that keep :data:`CARE_WORDS` names matchable."""

_CANDY_WORDS = ("שוקולד", "בשוקולד", "חנוכיה", "הפתעה", "קינדר", "ממתק", "פסחא")
_POACHED_WORDS = ("עלומות", "עלומה", "עלומים", "ביצות")
_SPREAD_SNACK_WORDS = ("ביסקוויט", "ביסקויט", "ביסקוויטים", "ריידי", "go", "GO", "גו")
_LETTERS_CLASS = "A-Za-zא-ת"
COMPOUND_EXCLUDES = (
    (
        frozenset({"תפוח", "תפוחי", "תפוחים"}),
        frozenset({"אדמה"}),
        f'(^|[^{WORD_CLASS}])(?:תפוח|תפוחי)\\s+אדמה($|[^{WORD_CLASS}])|תפו"א',
    ),
    (
        frozenset({"ביצים", "ביצה", "ביצי", "ביץ"}),
        frozenset(_CANDY_WORDS),
        f"(^|[^{WORD_CLASS}])(?:{'|'.join(_CANDY_WORDS)})($|[^{WORD_CLASS}])",
    ),
    (
        # A carton of eggs, not frozen poached eggs ("ביצות עלומות קפואות").
        frozenset({"ביצים", "ביצה", "ביצי", "ביץ"}),
        frozenset(_POACHED_WORDS),
        f"(^|[^{WORD_CLASS}])(?:{'|'.join(_POACHED_WORDS)})($|[^{WORD_CLASS}])",
    ),
    (
        # The spread, not the brand's biscuits or snack packs ("נוטלה ביסקוויט",
        # "נוטלה בי ריידי", "נוטלה & GO").
        frozenset({"נוטלה"}),
        frozenset(_SPREAD_SNACK_WORDS),
        f"(^|[^{_LETTERS_CLASS}])(?:{'|'.join(_SPREAD_SNACK_WORDS)})($|[^{_LETTERS_CLASS}])",
    ),
    (
        # Jam, not dulce de leche or onion relish ("ריבת חלב", "ריבת בצל").
        frozenset({"ריבה"}),
        frozenset({"חלב", "בצל"}),
        f"(^|[^{WORD_CLASS}])ריבת\\s+(?:חלב|בצל)($|[^{WORD_CLASS}])",
    ),
)
"""``(words, needed, regex)``: when ``q`` has one of ``words`` but none of ``needed``,
names matching ``regex`` never match (apples are not "תפוח אדמה", eggs are not "ביצי
שוקולד")."""

DEMOTED_WORDS = (
    "במילוי",
    "למילוי",
    "בטעם",
    "מתוק",
    "מתוקה",
    "ממותק",
    "מסוכר",
    "מסוכרת",
    "נטול",
    "ללא",
    "דיאט",
    "דייט",
    "דיאטה",
    "diet",
    "זירו",
    "zero",
    "לייט",
    "אורגני",
    "אורגנית",
    "אורגניים",
    "עצם",
    "תופח",
    "אומגה",
    # Seasoned or processed, not the plain raw item.
    "מתובל",
    "מתובלת",
    "ומתובל",
    "לקציצות",
    "לקבב",
    "ממורקן",
    "מושרה",
    "מיובש",
    "מיובשת",
    "מיובשים",
    "מיובשות",
    "קצוץ",
    "מטוגן",
    "מקורמל",
    "מגורד",
    "מגורדת",
    "מגורדים",
    "מגורר",
    "מגוררת",
    # A lower grade of the same product ("שמן זית מזוכך").
    "מזוכך",
    "מזוככת",
    # Preserved or roasted produce, not the fresh item ("פלפלים קלויים על האש").
    "קלוי",
    "קלויה",
    "קלויים",
    "קלויות",
    "האש",
    "כבוש",
    "כבושה",
    "כבושים",
    "כבושות",
    "בחומץ",
    "במלח",
    "בשימורים",
    "פיקנטי",
    "פיקנטית",
    "פיקנטיים",
    "פיקנטיות",
    # Ready for the microwave: a small prepared bag, not the produce.
    "למיקרוגל",
    "במיקרוגל",
    # Cans: a "שישית מירינדה" is six 1.5 L bottles, not "מירינדה פחיות 6*330".
    "פחית",
    "פחיות",
    "פחי",
    # A prepared salad is not the raw item ("כרוב במיונז", "סלט טונה").
    "סלט",
    "במיונז",
    # Smoked fish is not the fish ("סלמון מעושן" for "סלמון", "טונה ... מעושן").
    "מעושן",
    "מעושנת",
    "מעושנים",
    "מעושנות",
    # Flavours of a snack.
    "ברביקיו",
    "צ'דר",
    "חמוץ",
    "חריף",
    "נוגט",
    "תות",
    "ירוק",
    "ירוקה",
    "ירוקים",
    "פיצה",
    "גריל",
    "מיקס",
    "וניל",
    "טעם",
    "הל",
    "לימון",
    "למון",
    "ליים",
    "נענע",
    # Hot chili is not the plain vegetable ("פלפל צ`ילי אדום 200גר" for "פלפל אדום").
    "צ'ילי",
    "צ`ילי",
    "צ׳ילי",
    "צילי",
    # Spelt / rye bakes are not the plain bread or pita.
    "כוסמין",
    "שיפון",
    # Sweets that share a flavour name ("לקקן פינפופ קולה", "יוגטה מקלות קולה").
    "מסטיק",
    "מסטיקים",
    "סוכריה",
    "סוכרייה",
    "סוכריות",
    "סוכריית",
    "לקקן",
    "לקקנים",
    "ממתק",
    "ממתקים",
    "יוגטה",
    "הובה",
    "פרוטי",
    "שוקולד",
    "בשוקולד",
    "בציפוי",
    "מצופה",
    "מצופים",
    # Small or kids' versions; a snack pack is not the jar ("נוטלה & GO").
    "בקטנה",
    "מיני",
    "go",
    "גו",
    "תינוק",
    "לתינוק",
    "תינוקות",
    "תינוקלין",
    "בייבי",
    "baby",
    "קידס",
    "kids",
    "ילדים",
    "לילדים",
    "לילד",
    # Another product under the same name: "נייר טואלט לח" (wet wipes), floor wipes.
    "לח",
    "רצפה",
    "לרצפה",
    "לניקוי",
)
"""Variants of the plain item: chosen only when nothing plain matches (unless in ``q``)."""

RED_MEAT_WORDS = frozenset({"בשר", "סטייק", "סטייקים", "אנטריקוט", "טחון"})
POULTRY_WORDS = ("עוף", "הודו", "פרגית", "פרגיות", "חזה", "פטם")
"""Plain "בשר טחון" / "סטייקים" means beef: poultry is demoted unless ``q`` names it."""
STEAK_WORDS = frozenset({"סטייק", "סטייקים", "אנטריקוט"})
NOT_BEEF_WORDS = (
    *POULTRY_WORDS,
    "בורגר",
    "המבורגר",
    "אלתית",
    "בקלה",
    "מוסר",
    "מושט",
    "אמנון",
    "דניס",
    "לברק",
    "הייק",
    "נסיכה",
    "נסיכת",
    "הנילוס",
    "טילפיה",
    "פנגסיוס",
    "פורל",
)
"""A "steak" of chicken, fish or a burger ("סטייק פרגיות עוף", "סטייק אלתית") is no
beef steak: never a match for a steak ``q`` that names none of these words (a store
without beef steak shows the item missing)."""
BRAND_TAILS = {"עוף": ("טוב",)}
"""A word that, followed by one of these, is a brand rather than the thing: plain
"עוף" is chicken, not "עוף טוב צונגו רצועות" (deli strips of the brand "עוף טוב")."""
MEAT_WORDS = RED_MEAT_WORDS | frozenset(
    {*POULTRY_WORDS, "שניצל", "שניצלים", "המבורגר", "המבורגרים", "קציצות", "קבב"}
)
PLANT_WORDS = (
    "תירס",
    "צמחוני",
    "צמחונית",
    "צמחוניים",
    "טבעול",
    "סויה",
    "טופו",
    "ירקות",
    "עדשים",
    "קינואה",
    "תרד",
    "ברוקולי",
)
"""Plain "שניצל" is meat: a vegetable or soy one ("שניצל תירס") is a variant."""
PRODUCE_WORDS = frozenset(
    {
        "עגבניה",
        "עגבנייה",
        "עגבניות",
        "מלפפון",
        "מלפפונים",
        "בצל",
        "פלפל",
        "פלפלים",
        "גזר",
        "לימון",
        "לימונים",
        "תפוז",
        "תפוזים",
        "קישוא",
        "קישואים",
        "חציל",
        "חצילים",
        "בטטה",
        "בטטות",
        "תפוח",
        "תפוחים",
        "בננה",
        "בננות",
        "אגס",
        "אגסים",
        "אפרסק",
        "אפרסקים",
        "נקטרינה",
        "נקטרינות",
        "קלמנטינה",
        "קלמנטינות",
        "מנגו",
        "רימון",
        "רימונים",
        "מלון",
        "אבטיח",
        "כרוב",
        "כרובית",
        "תות",
        "תותים",
        "ענבים",
        "אבוקדו",
        "חסה",
        "שום",
        "פטרוזיליה",
        "כוסברה",
        "שמיר",
        "סלק",
    }
)
"""Fresh fruit and vegetables: a frozen pack ("תות שדה קפוא 500גר") is a variant."""
FROZEN_WORDS = (
    "קפוא",
    "קפואה",
    "קפואים",
    "קפואות",
    "מוקפא",
    "מוקפאת",
    "מוקפאים",
    "מוקפאות",
    "סנפרוסט",
)
_SMALL_PEPPER_WORDS = (
    "צומה",
    "טינקרבל",
    "שיפקונית",
    "חריפים",
    "חריפה",
    "ננס",
    "סנאק",
)
QUALIFIER_DEMOTES = {
    "כרוב": ("אדום", "סגול", "ניצנים", "ניצני"),
    "בצל": ("סגול", "אדום"),
    # Plain "פלפל" is a bell pepper, not snack, mini or hot peppers.
    "פלפל": _SMALL_PEPPER_WORDS,
    "פלפלים": _SMALL_PEPPER_WORDS,
    "עוף": (
        "טחון",
        "שניצל",
        "נקניק",
        "נקניקיות",
        "פסטרמה",
        "קורנביף",
        "סלמי",
        "כבד",
        "כבדי",
        "לבבות",
        "קורניש",
    ),
}
"""Plain "כרוב" is white cabbage, plain "בצל" a yellow onion, plain "עוף" a chicken (not
ground chicken or a deli product): the qualified one is a variant unless ``q`` names
it."""

_PACK_SPELLINGS = {
    6: ("שישיה", "שישייה", "שישית", "שישיית", "שישיות", "שישייות"),
    4: ("רביעיה", "רביעייה", "רביעית", "רביעיית", "רביעיות", "רביעייות"),
    3: ("שלישיה", "שלישייה", "שלישית", "שלישיית", "שלישיות", "שלישייות"),
}
PACK_WORDS = {word: count for count, words in _PACK_SPELLINGS.items() for word in words}
"""A pack of N of the item ("שישית מירינדה"). Spellings of the same count match each
other and an "N*size" count."""
GENERIC_PACK_WORDS = frozenset({"מארז", "מארזי"})
"""A pack of an unknown count: dropped first by :func:`reduced_queries`, never a product."""

_PACK_MARKERS = r"[0-9]\s*[*xX×]\s*[0-9]|שישי|מארז|רביעי|שלישי"
"""Names of multi-packs: excluded when a dropped pack word already multiplies the qty,
demoted when ``q`` names no pack."""

SIZE_WORDS = frozenset({"שלב", "מידה", "מס'", "מספר"})
"""A size of the item ("טיטולים שלב 3"): never dropped, nor the number after it."""
_BABY_WORDS = ("תינוק", "תינוקות", "לתינוק", "לתינוקות", "בייבי")
TOKEN_SYNONYMS = {
    "שלב": ("מידה",),
    "מידה": ("שלב",),
    "חיתולים": ("טיטולים",),
    "טיטולים": ("חיתולים",),
    **{w: tuple(o for o in _BABY_WORDS if o != w) for w in _BABY_WORDS},
    # Both spellings are common: "מים מינרלים מי עדן", "נביעות+ מים מינרליים".
    "מינרלים": ("מינרליים",),
    "מינרליים": ("מינרלים",),
    # Jam is named in the construct form or as a confiture ("טרו ריבת תות",
    # "קונפיטורת משמש"); "ריבת חלב" is excluded (:data:`COMPOUND_EXCLUDES`).
    "ריבה": ("ריבת", "קונפיטורה", "קונפיטורת"),
}
"""Words that name the same thing; each also matches the others."""
PHRASE_SYNONYMS = {
    "סבון כלים": ("נוזל כלים", "ג'ל כלים"),
    "נייר סופג": ("מגבות נייר",),
    "נייר כסף": ("רדיד אלומיניום", "נייר אלומיניום"),
    "קולה": ("קוקה קולה",),
    "נוזל כביסה": ("ג'ל כביסה",),
    "נוזל לכביסה": ("נוזל כביסה", "ג'ל כביסה"),
    "ג'ל כביסה": ("נוזל כביסה",),
    "נייר מגבת": ("מגבות נייר",),
    "מגבות נייר": ("נייר מגבת",),
    # Pads are named by the brand that leads the shelf, without "היגייניות".
    "תחבושות היגייניות": ("אולוויז תחבושות", "תחבושות"),
}
"""Other names of a product: they fill the stores where ``q`` itself matches nothing, or
only a variant ("קולה זירו" for "קולה" where "קוקה-קולה" is sold)."""
PREFERRED_NAMES = {"קולה": "קוקה קולה"}
"""A word a list uses for one brand: plain "קולה" (also "שישית קולה") is Coca-Cola, so
the brand's name is matched first and RC / Pepsi only fill the stores without it
(:func:`preferred_query`)."""
GENERIC_WORDS = frozenset(
    {
        "שקיות",
        "שקית",
        "סבון",
        "נייר",
        "מגבות",
        "מגבת",
        "ניילון",
        "כלים",
        "נוזל",
        "אבקה",
        "אבקת",
        "ג'ל",
        "תרסיס",
        "ספריי",
        "חטיף",
        "משקה",
        "מיץ",
        "רוטב",
        "תבלין",
        "תחליב",
        *_BABY_WORDS,
    }
)
"""Words that do not name a product on their own: a fallback never keeps only these."""
KIND_WORDS = frozenset(
    {
        "שמן",
        "שמפו",
        "מרכך",
        "סבון",
        "קרם",
        "תחליב",
        "משחה",
        "משחת",
        "נוזל",
        "אבקה",
        "אבקת",
        "ג'ל",
        "מגבונים",
        "ספריי",
        "תרסיס",
    }
)
"""Words that say what kind of product it is: a fallback never drops one ("ג'ונסון
שמן" is never "ג'ונסון" shampoo, "בייבי שמן" never a "בייבי ביס" snack)."""

# Size units of a ``q`` (quote marks removed): (dimension, factor to g / ml / units).
_SIZE_UNITS = {
    "גרם": ("m", 1),
    "גר": ("m", 1),
    "ג": ("m", 1),
    "g": ("m", 1),
    "gr": ("m", 1),
    "קג": ("m", 1000),
    "קילו": ("m", 1000),
    "קילוגרם": ("m", 1000),
    "kg": ("m", 1000),
    "ליטר": ("v", 1000),
    "ליטרים": ("v", 1000),
    "ל": ("v", 1000),
    "l": ("v", 1000),
    "מל": ("v", 1),
    "מיליליטר": ("v", 1),
    "ml": ("v", 1),
    "יח": ("u", 1),
    "יחידות": ("u", 1),
    "יחידה": ("u", 1),
    "גלילים": ("u", 1),
    "גליל": ("u", 1),
    "גלילי": ("u", 1),
}
_NUMBER = re.compile(r"[0-9]+(?:[.,][0-9]+)?")
_DECIMAL = re.compile(r"[0-9]+[.,][0-9]+")
_GLUED_SIZE = re.compile(r"([0-9]+(?:[.,][0-9]+)?)(\D.*)")
_QUOTES = re.compile("[\"'׳״]")


def _unit_of(word: str) -> tuple[str, int] | None:
    return _SIZE_UNITS.get(_QUOTES.sub("", word).lower())


@dataclass(frozen=True, slots=True)
class SizeHint:
    """A pack size asked for: ``dim`` 'm' (g) / 'v' (ml) / 'u' (units), or None when
    the unit is unknown ("קולה 1.5": compared with the product's own ``unit_qty``)."""

    dim: str | None
    value: float


def split_size(tokens: Sequence[str]) -> tuple[list[str], list[str], SizeHint | None]:
    """``(name tokens, size tokens, hint)``: the first size in ``tokens`` taken out.

    A size is a number followed by a unit ("80 גרם", "1 ליטר"), a number glued to its unit
    ("4ל", "700מל") or a bare decimal ("1.5"). A bare integer stays a name token, as does a
    number after a size word ("שלב 3"). Nothing is taken out when no name token is left.
    """
    names: list[str] = []
    sizes: list[str] = []
    hint: SizeHint | None = None
    k = 0
    while k < len(tokens):
        tok = tokens[k]
        after_size_word = k > 0 and tokens[k - 1] in SIZE_WORDS
        if hint is None and not after_size_word:
            value: float | None = None
            dim: str | None = None
            used = 1
            if _NUMBER.fullmatch(tok):
                unit = _unit_of(tokens[k + 1]) if k + 1 < len(tokens) else None
                if unit is not None:
                    value, dim, used = (
                        float(tok.replace(",", ".")) * unit[1],
                        unit[0],
                        2,
                    )
                elif _DECIMAL.fullmatch(tok):
                    value = float(tok.replace(",", "."))
            else:
                glued = _GLUED_SIZE.fullmatch(tok)
                unit = _unit_of(glued.group(2)) if glued else None
                if glued and unit is not None:
                    value = float(glued.group(1).replace(",", ".")) * unit[1]
                    dim = unit[0]
            if value is not None and value > 0:
                hint = SizeHint(dim, value)
                sizes += tokens[k : k + used]
                k += used
                continue
        names.append(tok)
        k += 1
    if not names:
        return list(tokens), [], None
    return names, sizes, hint


_LETTERS = "A-Za-zא-ת"


def _words_regex(words: Iterable[str]) -> str | None:
    """Any of ``words`` as a whole word; a digit is a boundary ("בייבי2ל")."""
    words = list(words)
    if not words:
        return None
    alts = "|".join(regex_escape(w) for w in words)
    return f"(^|[^{_LETTERS}])(?:{alts})($|[^{_LETTERS}])"


_START = r"^(?:[0-9]+\s+|[0-9]+(?=[A-Za-zא-ת]))?"
"""Start of a name, past a leading pack count ("12 ביצי משק L" starts with "ביצים",
"42טיטולים פרימיום" with "טיטולים")."""


def _token_regex(
    token: str, forms: tuple[str, ...], not_before: Sequence[str] = ()
) -> str:
    """Whole-word regex of one token; a pack word also matches "6*330" / "330*6"; a size
    word may be glued to its number ("מידה3"). ``not_before``: words that must not
    follow it (a brand: "עוף" never as the "עוף" of "עוף טוב")."""
    right = "($|[^A-Za-zא-ת])" if token in SIZE_WORDS else _right(token)
    guard = ""
    if not_before:
        tails = "|".join(regex_escape(w) for w in not_before)
        guard = f"(?![\\s\\-־]+(?:{tails})($|[^A-Za-zא-ת]))"
    word = _left(token) + _alternatives(forms) + guard + right
    count = PACK_WORDS.get(token)
    if count is None:
        return word
    times = r"\s*[*xX×]\s*"
    return f"(?:{word}|(^|[^0-9]){count}{times}[0-9]|[0-9]{times}{count}($|[^0-9]))"


def token_forms(token: str, *, construct: bool = False) -> tuple[str, ...]:
    """Forms a ``q`` token matches: every spelling of a pack word of the same count, else
    :func:`word_forms` plus :data:`TOKEN_SYNONYMS`."""
    count = PACK_WORDS.get(token)
    if count is not None:
        return (token, *(w for w in _PACK_SPELLINGS[count] if w != token))
    forms = list(word_forms(token, construct=construct))
    for synonym in TOKEN_SYNONYMS.get(token, ()):
        forms += word_forms(synonym)
    return tuple(dict.fromkeys(forms))


@dataclass(frozen=True, slots=True)
class QueryPatterns:
    """SQL patterns of one normalized ``q``."""

    q: str
    case_insensitive: bool
    likes: tuple[str, ...]
    """``LIKE`` prefilter per token: the part every form of it shares (index-served)."""
    tokens: tuple[str, ...]
    """Whole-word regex per token: every one must match."""
    exact: str
    """The whole name is the phrase (bucket 0)."""
    prefix: str
    """The name starts with the phrase (bucket 1)."""
    head: str
    """The name starts with the first token (bucket 2, with every token somewhere)."""
    phrase: str
    """The phrase anywhere in the name (bucket 3); else bucket 4, all tokens."""
    exclude: str | None
    """Names never matched: :data:`EXCLUDED_WORDS` not in ``q`` (and pack markers)."""
    demote: str | None
    """Names ranked after plain ones: :data:`DEMOTED_WORDS` not in ``q``, multi-packs."""
    hint: SizeHint | None = None
    """Pack size asked for (from ``q``, else from the item's amount)."""
    multi_word: bool = False
    hint_in_q: bool = False
    """The hint is a size written in ``q`` ("במבה 80 גרם"): it picks the reference by
    size. An amount hint ("750 גרם" of bread) only prefers its dimension there (weighed
    or by weight over per unit), so a rare 750 g loaf never beats the common one."""
    amount: float | None = None
    """The whole amount asked for when ``q`` names the size of one piece ("מים מינרלים
    1.5 ליטר" x 6: 9000 ml), in the hint's unit."""
    similar_bucket: int = 2
    """Worst bucket a substitute may come from (:data:`SIMILAR_MAX_BUCKET`, or
    :data:`KIND_MAX_BUCKET` for a care or cleaning product named by its kind)."""
    hidden_packs: bool = False
    """``q`` names no pack and the item asks for a few: a drink whose volume is a
    hidden pack (:data:`HIDDEN_PACK_ML`: "קוקה קולה משקה קולה" filed as 9 L) is a
    variant, as a named multi-pack is. Six waters may still be that pack."""


def query_patterns(
    q: str,
    *,
    single_units: bool = False,
    hint: SizeHint | None = None,
    split_sizes: bool = True,
    few: bool = False,
) -> QueryPatterns | None:
    """Patterns for ``q``; None when nothing is left after normalization.

    ``single_units``: also exclude multi-pack names (the qty is already multiplied).
    ``hint``: a size to use when ``q`` itself names none (the item's "750 גרם").
    ``split_sizes``: False keeps a size in ``q`` as name tokens (search).
    ``few``: the item asks for fewer than :data:`FEW_ITEMS` ("קולה" x 1): a hidden
    pack is a variant (:attr:`QueryPatterns.hidden_packs`).
    """
    q = normalize_query(q)
    if not q:
        return None
    raw = q.split(" ")[:MAX_TOKENS]
    tokens, _, own_hint = split_size(raw) if split_sizes else (raw, [], None)
    last = len(tokens) - 1
    forms = [token_forms(t, construct=k < last) for k, t in enumerate(tokens)]
    asked = {f.lower() for fs in forms for f in fs}
    # A pack word may stand anywhere in a name ("קוקה קולה שישייה 1.5" for "שישית קוקה
    # קולה"): the phrase is the other words, optionally after the pack word.
    packs = [k for k, t in enumerate(tokens) if t in PACK_WORDS]
    core = [k for k in range(len(tokens)) if k not in packs] or list(range(len(tokens)))
    start = _START
    if packs and len(core) < len(tokens):
        start += "(?:" + _alternatives(forms[packs[0]]) + r"[\s\-־]+)?"
    phrase = _alternatives(forms[core[0]])
    for prev, k in zip(core, core[1:], strict=False):
        # A size word may be glued to its number: "מידה3".
        glued = tokens[prev] in SIZE_WORDS and _DIGITS.fullmatch(tokens[k])
        # Words are separated by spaces or a hyphen / maqaf ("קוקה-קולה").
        phrase += (r"\s*" if glued else r"[\s\-־]+") + _alternatives(forms[k])
    left, right = _left(tokens[core[0]]), _right(tokens[core[-1]])
    excludes = [_words_regex(w for w in EXCLUDED_WORDS if w not in asked)]
    excludes += [
        regex
        for words, needed, regex in COMPOUND_EXCLUDES
        if asked & words and not asked & needed
    ]
    # A baby product ("שמן תינוקות") is body care itself: "שמן גוף לתינוק" is the item.
    if not asked & (set(CARE_WORDS) | CARE_QUERY_WORDS | set(_BABY_WORDS)):
        excludes.append(_words_regex(CARE_WORDS))
    if asked & STEAK_WORDS and not asked & set(NOT_BEEF_WORDS):
        excludes.append(_words_regex(NOT_BEEF_WORDS))
    if single_units:
        excludes.append(_PACK_MARKERS)
    exclude = "|".join(x for x in excludes if x) or None
    head = head_index(tokens)
    brand_guard = {
        k: tails
        for k, t in enumerate(tokens)
        if k == head
        for tails in [tuple(w for w in BRAND_TAILS.get(t, ()) if w not in asked)]
        if tails
    }
    demoted = [w for w in DEMOTED_WORDS if w not in asked]
    if asked & RED_MEAT_WORDS:
        demoted += [w for w in POULTRY_WORDS if w not in asked]
    if asked & MEAT_WORDS:
        demoted += [w for w in PLANT_WORDS if w not in asked]
    if asked & PRODUCE_WORDS:
        demoted += [w for w in FROZEN_WORDS if w not in asked]
    for word, others in QUALIFIER_DEMOTES.items():
        if word in tokens:
            demoted += [w for w in others if w not in asked]
    demote = _words_regex(demoted)
    demote_packs = not single_units and not any(
        t in PACK_WORDS or t in GENERIC_PACK_WORDS for t in tokens
    )
    if demote_packs:
        demote = _PACK_MARKERS if demote is None else f"{demote}|{_PACK_MARKERS}"
    return QueryPatterns(
        q=q,
        hidden_packs=demote_packs and few,
        case_insensitive=_LATIN.search(q) is not None,
        likes=tuple(
            "%" if t in PACK_WORDS else f"%{like_escape(_common_prefix(f))}%"
            for t, f in zip(tokens, forms, strict=True)
        ),
        tokens=tuple(
            _token_regex(t, f, brand_guard.get(k, ()))
            for k, (t, f) in enumerate(zip(tokens, forms, strict=True))
        ),
        exact=f"^{start[len(_START) :]}{phrase}[^{WORD_CLASS}]*$",
        prefix=start + phrase + right,
        head=start + _alternatives(forms[core[0]]) + _right(tokens[core[0]]),
        phrase=left + phrase + right,
        exclude=exclude,
        demote=demote,
        hint=own_hint if own_hint is not None else hint,
        amount=hint.value
        if own_hint is not None and hint is not None and hint.dim == own_hint.dim
        else None,
        multi_word=sum(t not in PACK_WORDS for t in tokens) > 1,
        hint_in_q=own_hint is not None,
        similar_bucket=KIND_MAX_BUCKET
        if sum(_is_content(t) for t in tokens) > 1
        and any(
            t in KIND_WORDS
            # Oil is food too ("פסטו ... עם שמן זית"): only body or baby oil.
            and (t != "שמן" or asked & (set(_BABY_WORDS) | set(CARE_WORDS)))
            for t in tokens
        )
        else SIMILAR_MAX_BUCKET,
    )


_CONTENT_TOKEN = re.compile("[א-ת]{2,}|[A-Za-z]{2,}")


def _is_content(token: str) -> bool:
    """A token that names a product (not a size, a percent, a letter or a pack word)."""
    return (
        token not in PACK_WORDS
        and token not in GENERIC_PACK_WORDS
        and token not in SIZE_WORDS
        and _unit_of(token) is None
        and _CONTENT_TOKEN.search(token) is not None
    )


def head_index(tokens: Sequence[str]) -> int | None:
    """Index of the head noun: the first token that names a product ("חזה" of "חזה
    עוף", "שקיות" of "שקיות סנדוויץ")."""
    return next((k for k, t in enumerate(tokens) if _is_content(t)), None)


def names_pack(q: str | None) -> bool:
    """``q`` names a pack ("שישית מירינדה", "מארז טיטולים"): its count is of packs."""
    if not q:
        return False
    return any(
        t in PACK_WORDS or t in GENERIC_PACK_WORDS
        for t in normalize_query(q).split(" ")
    )


def _names_a_product(tokens: Sequence[str]) -> bool:
    """Some word names a product; two generic words together do too ("נייר מגבת",
    "נוזל כלים"), one alone never ("סבון")."""
    content = [t for t in tokens if _is_content(t)]
    return len(content) >= 2 or (
        bool(content) and not all(t in GENERIC_WORDS for t in content)
    )


def reduced_queries(q: str) -> list[tuple[str, int]]:
    """Fallbacks for a ``q`` no store matches: ``q`` minus one token, best first.

    Each is ``(query, qty factor)``. Pack words go first ("מארז טיטולים" -> "טיטולים";
    "שישית מירינדה" -> 6 x "מירינדה"), then numbers, then words from the last
    ("דוריטוס סגול" -> "דוריטוס"). A size word and the number after it are never dropped
    ("טיטולים שלב 3" never becomes "טיטולים" or "שלב 3"), nor the first word naming a
    product ("שקיות סנדוויץ" never becomes "סנדוויץ"); a size in ``q`` is kept, and a
    variant left without a word naming a product ("סבון", "שקיות") is skipped.
    """
    q = normalize_query(q)
    all_tokens = q.split(" ")[:MAX_TOKENS] if q else []
    tokens, sizes, _ = split_size(all_tokens)
    protected = {
        k
        for k, t in enumerate(tokens)
        if t in SIZE_WORDS or (k > 0 and tokens[k - 1] in SIZE_WORDS)
    }
    # The first word naming a product is the head noun ("שקיות" of "שקיות סנדוויץ"):
    # without it the rest names another product ("סנדוויץ" spread).
    head = head_index(tokens)
    if head is not None:
        protected.add(head)
    protected |= {k for k, t in enumerate(tokens) if t in KIND_WORDS}
    packs = [
        k for k, t in enumerate(tokens) if t in PACK_WORDS or t in GENERIC_PACK_WORDS
    ]
    numbers = [
        k
        for k in range(len(tokens) - 1, -1, -1)
        if k not in packs and _CONTENT_TOKEN.search(tokens[k]) is None
    ]
    words = [
        k for k in range(len(tokens) - 1, -1, -1) if k not in packs and k not in numbers
    ]
    out: list[tuple[str, int]] = []
    for k in packs + numbers + words:
        if k in protected:
            continue
        rest = tokens[:k] + tokens[k + 1 :]
        if rest and _names_a_product(rest):
            out.append((" ".join(rest + sizes), PACK_WORDS.get(tokens[k], 1)))
    return list(dict.fromkeys(out))


CONTAINER_WORDS = frozenset({"בקבוק", "בקבוקי", "בקבוקים"})
DRINK_WORDS = frozenset(
    {
        "מים",
        "סודה",
        "קולה",
        "קוקה",
        "ספרייט",
        "פאנטה",
        "מירינדה",
        "מיץ",
        "יין",
        "בירה",
        "משקה",
        "שמן",
        "חלב",
    }
)
"""What a bottle holds: "6 בקבוקי מים" is six of the water, never "בקבוק מים חמים"."""


def without_containers(q: str) -> str:
    """``q`` without a bottle word before what it holds ("בקבוקי מים מינרלים 1.5 ליטר"
    -> "מים מינרלים 1.5 ליטר"); "בקבוק תינוק" stays as typed."""
    tokens = normalize_query(q).split(" ")
    kept = [
        t
        for k, t in enumerate(tokens)
        if not (
            t in CONTAINER_WORDS
            and k + 1 < len(tokens)
            and tokens[k + 1] in DRINK_WORDS
        )
    ]
    return " ".join(kept) if kept else q


def pack_alternative(q: str) -> tuple[str, int] | None:
    """``q`` without its pack word as ``(query, count)`` ("שישית מירינדה" -> ("מירינדה",
    6)); None when ``q`` names no counted pack or nothing would be left."""
    q = normalize_query(q)
    tokens = q.split(" ")[:MAX_TOKENS] if q else []
    counts = [PACK_WORDS[t] for t in tokens if t in PACK_WORDS]
    rest = [t for t in tokens if t not in PACK_WORDS]
    if not counts or not rest or not _names_a_product(rest):
        return None
    return " ".join(rest), counts[0]


def synonym_alternatives(q: str) -> list[str]:
    """``q`` with a known phrase replaced by each of its :data:`PHRASE_SYNONYMS`."""
    q = normalize_query(q)
    out: list[str] = []
    padded = f" {q} "
    for phrase, others in PHRASE_SYNONYMS.items():
        if f" {phrase} " in padded:
            out += [
                padded.replace(f" {phrase} ", f" {o} ").strip()
                for o in others
                if f" {o} "
                not in padded  # "קוקה קולה" already says "קולה"'s other name
            ]
    return out


def non_product_regex(q: str) -> str | None:
    """Regex of the :data:`NON_PRODUCT_WORDS` that ``q`` does not ask for (search drops
    names with one)."""
    asked = set(normalize_query(q).split(" "))
    return _words_regex(w for w in NON_PRODUCT_WORDS if w not in asked)


def preferred_query(q: str) -> str | None:
    """``q`` with its word of :data:`PREFERRED_NAMES` spelled out ("שישית קולה" ->
    "שישית קוקה קולה", "קולה 1.5 ליטר" -> "קוקה קולה 1.5 ליטר"); None unless that word
    is the only one naming the product ("פפסי קולה", "קולה אר סי" stay as typed)."""
    tokens = normalize_query(q).split(" ")[:MAX_TOKENS]
    names, _, _ = split_size(tokens)
    content = [t for t in names if _is_content(t)]
    if len(content) != 1 or content[0] not in PREFERRED_NAMES:
        return None
    word = content[0]
    k = tokens.index(word)
    return " ".join([*tokens[:k], PREFERRED_NAMES[word], *tokens[k + 1 :]])


_PACK_TIMES = re.compile(r"([0-9]+(?:[.,][0-9]+)?)\s*[*xX×]\s*([0-9]+(?:[.,][0-9]+)?)")
_PACK_UNITS = re.compile(
    r"(?<![0-9.])([0-9]+)\s*(?:יח[א-ת]*|ביצים|ביצי)(?![א-ת])"
    r"|(?<=\s)([0-9]{1,2})י$"
)
"""A count of units: "12 יח", "6 יחידות", a cut "6 יחיד" ("לחמניות אנג'ל 6 יחיד"),
"יח" cut after its first letter at the end of a name ("טונה פוסידון במים 4י")."""
_LEADING_COUNT = re.compile(r"^([0-9]+)\s*(ביצ[א-ת]*|[א-ת]+(?:ים|ות))(?![א-ת])")
"""A leading count of a plural noun ("30 ביצים L", "10 פיתות", glued "8פיתות"), not "7
אפ" or "2 ליטר"."""
_GLUED_CONSTRUCT_COUNT = re.compile(r"^([0-9]{1,2})([א-ת]{3,}י)[.\s]")
"""A count glued to a construct plural that opens the name ("4מגבוני.לתינוק" is four
packs of wipes)."""
_SLASH_COUNT = re.compile(r"[0-9]\s*(?:ג|גר|גרם|מל|מ\"ל|ל|ליטר)\s+1/([0-9]{1,2})$")
"""A pack of N written "1/N" right after the size of one piece ("טונה במים 140ג 1/4",
"לף בראון בקבוק 330מ"ל 1/6"): ``unit_qty`` is the size of one piece. Not a bare "1/3"
("גסטרונום נירוסטה 1/3" is a tray size)."""
_PACK_NAME_WORDS = (("שמיני", 8), ("שישי", 6), ("רביעי", 4), ("שלישי", 3))
MAX_PACK_COUNT = 60
_TRAILING_COUNT = re.compile(r"(?<![0-9.,*xX×])\s([0-9]{1,2})$")
"""A drinks pack whose name ends in its bottle count ("מים מינרלים מי עדן 6", 9 L)."""
_BOTTLE_ML = (150, 2500)
"""Volume of one bottle or can: a trailing count is a pack count only if each piece of
the pack falls in this range."""
_TRAILING_COUNTS = frozenset({2, 3, 4, 6, 8, 9, 10, 12, 18, 24})
MAX_BOTTLE_ML = _BOTTLE_ML[1]
HIDDEN_PACK_ML = {9000: 6}
"""Drink volumes that are always a pack of bottles (9 L = 6 x 1.5 L)."""
FEW_ITEMS = 3
"""An item asking for fewer than this many ("קולה" x 2) wants single bottles, not a
pack whose volume hides six of them."""


def _trailing_bottles(
    name: str, unit_qty: Decimal | None, unit_type: str | None
) -> int | None:
    """Bottle count at the end of a drinks pack's name, if its volume splits into
    bottles ("מי עדן 6" at 9 L = 6 x 1.5 L; "מים 2" at 2 L is a size, not a count)."""
    match = _TRAILING_COUNT.search(name.strip())
    if match is None or unit_qty is None or unit_qty <= 0:
        return None
    before = name.strip()[: match.start()].split()
    if before and before[-1] in SIZE_WORDS:
        # "שמן זית כתית מספר 2" is a grade, not two bottles.
        return None
    count = int(match.group(1))
    if count not in _TRAILING_COUNTS:
        return None
    if unit_type == "ליטר":
        ml = float(unit_qty) * 1000
    elif unit_type == "מיליליטר":
        ml = float(unit_qty)
    else:
        return None
    if Decimal(count) == unit_qty:
        return None
    return count if _BOTTLE_ML[0] <= ml / count <= _BOTTLE_ML[1] else None


def _pieces_by_size(
    name: str, unit_qty: Decimal | None, unit_type: str | None
) -> int | None:
    """Pieces of a pack whose name gives one piece's size and whose ``unit_qty`` the
    whole pack's ("מים סן בנדטו 500 מ\"ל" filed as 3 ליטר: 6 bottles)."""
    dim_factor = _UNIT_DIMS.get(unit_type or "")
    if dim_factor is None or dim_factor[0] not in ("m", "v") or not unit_qty:
        return None
    _, _, hint = split_size(name.split())
    if hint is None or hint.dim != dim_factor[0] or hint.value <= 0:
        return None
    ratio = float(unit_qty) * dim_factor[1] / hint.value
    count = round(ratio)
    if 2 <= count <= MAX_PIECES_BY_SIZE and abs(ratio - count) <= 0.02 * count:
        return count
    return None


MAX_PIECES_BY_SIZE = 24


def pack_count(
    name: str | None, unit_qty: Decimal | None, unit_type: str | None
) -> int:
    """How many pieces one pack holds: 12 for "ביצים L 12 יח*" (also when ``unit_qty`` says
    1), 4 for "טונה 4*160ג" or "... רביעייה", 6 for "מים 500 מ\"ל" filed as 3 L or
    "מי עדן 6" filed as 9 L, else 1."""
    if unit_type == "יחידות" and unit_qty is not None and unit_qty > 1:
        if unit_qty == unit_qty.to_integral_value() and unit_qty <= MAX_PACK_COUNT:
            return int(unit_qty)
    text_ = name or ""
    found: int | None = None
    times = _PACK_TIMES.search(text_)
    if times:
        sides = [s.replace(",", ".") for s in times.groups()]
        whole = [int(s) for s in sides if s.isdigit()]
        if whole:
            found = min(whole)
    if found is None:
        units = _PACK_UNITS.search(text_)
        if units:
            found = int(units.group(1) or units.group(2))
    if found is None:
        lead = _LEADING_COUNT.match(text_)
        if lead and _unit_of(lead.group(2)) is None:
            found = int(lead.group(1))
    if found is None:
        glued = _GLUED_CONSTRUCT_COUNT.match(text_)
        if glued and _unit_of(glued.group(2)) is None:
            found = int(glued.group(1))
    if found is None:
        slash = _SLASH_COUNT.search(text_.strip())
        if slash:
            found = int(slash.group(1))
    if found is None:
        found = _pieces_by_size(text_, unit_qty, unit_type)
    if found is None:
        found = _trailing_bottles(text_, unit_qty, unit_type)
    if found is None and unit_type in ("ליטר", "מיליליטר") and unit_qty:
        # No single bottle holds 9 L: "מים מינרליים נביעות" filed as 9 L is 6 x 1.5 L.
        ml = float(unit_qty) * (1000 if unit_type == "ליטר" else 1)
        found = HIDDEN_PACK_ML.get(round(ml))
    if found is None:
        for word, count in _PACK_NAME_WORDS:
            if word in text_:
                found = count
                break
    if found is None or not 1 < found <= MAX_PACK_COUNT:
        return 1
    return found


@dataclass(frozen=True, slots=True)
class ProductShape:
    """What pricing needs to know about a product's pack."""

    weighted: bool
    dim: str | None
    """'m' grams (weighed goods too), 'v' millilitres, 'u' units, 'l' metres."""
    size: float | None
    """Pack size in the base unit of ``dim``; 1000 for a weighed product."""
    pack: int
    """Pieces per pack (:func:`pack_count`)."""


_UNIT_DIMS = {
    "גרם": ("m", 1),
    "קילוגרם": ("m", 1000),
    "מיליליטר": ("v", 1),
    "ליטר": ("v", 1000),
    "יחידות": ("u", 1),
    "מטרים": ("l", 1),
}


ALT_NAMES_SEP = " | "
"""Between two spellings in ``products.alt_names``."""
_WEIGHT_UNITS = frozenset({"גרם", "קילוגרם"})


def product_shape(
    name: str | None,
    unit_qty: Decimal | None,
    unit_type: str | None,
    weighted: bool,
    alt_names: str | None = None,
) -> ProductShape:
    """:class:`ProductShape` of a product row (same rules as the matching SQL).

    A count the stored name lacks may be in another chain's spelling (``alt_names``):
    "פיתות 500גר פרו" is "8פיתות פרו חלבון500" elsewhere, "לחמניות אנג'ל 6 יחיד" is
    "לחמניות בשקית 6*75 גרם". Only for goods sold by weight: a chain may sell a
    bottle's barcode as its six-pack ("סודה שישייה" for the 1.5 L bottle), and a wipes
    pack counted in units says "4*56" for four packs of 56."""
    pack = pack_count(name, unit_qty, unit_type)
    if pack == 1 and alt_names and not weighted and unit_type in _WEIGHT_UNITS:
        for spelling in alt_names.split(ALT_NAMES_SEP):
            pack = pack_count(spelling.strip(), unit_qty, unit_type)
            if pack > 1:
                break
    if weighted:
        return ProductShape(True, "m", 1000.0, 1)
    dim_factor = _UNIT_DIMS.get(unit_type or "")
    if dim_factor is None:
        return ProductShape(False, None, None, pack)
    size = (
        None if unit_qty is None or unit_qty <= 0 else float(unit_qty) * dim_factor[1]
    )
    if dim_factor[0] == "u" and pack > 1 and (size is None or size <= 1):
        size = float(pack)  # "חיתולי במבינו 50יח" filed as 1 unit
    return ProductShape(False, dim_factor[0], size, pack)


@dataclass(frozen=True, slots=True)
class Candidate:
    """A product a store sells for one ``q``."""

    barcode: str
    price: Decimal
    exact: bool
    qty_factor: int = 1
    """Multiplies the requested qty (a dropped pack word: "שישית" -> 6)."""
    target_dim: str | None = None
    target_size: float | None = None
    """The size the item asks for: the size hint, else the reference product's size."""
    variant: bool = False
    """A :data:`DEMOTED_WORDS` / multi-pack name that ``q`` lacks ("קולה זירו")."""
    alt_only: bool = False
    """Only another chain's spelling (``alt_names``) has the words of ``q``."""


def _hint_sql(i: int, pat: QueryPatterns, params: dict[str, object]) -> str:
    """Distance of a product's pack size from the size hint (0 without one)."""
    if pat.hint is None:
        return "0"
    params[f"hv{i}"] = pat.hint.value
    if pat.hint.dim is None:
        return f"""CASE WHEN p.unit_qty > 0
                        THEN round(abs(ln(p.unit_qty::float8 / :hv{i}))::numeric, 1)
                        ELSE {UNKNOWN_SIZE_DISTANCE} END"""
    params[f"hd{i}"] = pat.hint.dim
    # A weighed product is sold in any amount: it fits every weight asked for (500 g of
    # tomatoes is not a 500 g punnet of cherry tomatoes).
    first = "WHEN p.is_weighted THEN 0" if pat.hint.dim == "m" else ""
    if pat.hint.dim == "u" and float(pat.hint.value).is_integer():
        # A count is often only in the name of a pack filed in metres or as 1 unit
        # ("נייר טואלט לילי פסטל32גל" for "32 גלילים").
        params[f"hn{i}"] = f"(^|[^0-9.]){int(pat.hint.value)}($|[^0-9.])"
        first = f"WHEN p.name_he ~ :hn{i} THEN 0"
    return f"""CASE {first}
                    WHEN ({_DIM_SQL}) = :hd{i} AND ({_SIZE_SQL}) > 0
                    THEN round(abs(ln(({_SIZE_SQL})::float8 / :hv{i}))::numeric, 1)
                    ELSE {UNKNOWN_SIZE_DISTANCE} END"""


_ALT_FLAVOUR = "(^|[^א-ת])ב?טעם[ +-]+(?!טבעי)[א-ת]"
"""A flavour in a spelling of ``alt_names`` ("טעם תפוח"), not "בטעם טבעי"."""


def alt_flavour_regex(q: str) -> str:
    """:data:`_ALT_FLAVOUR` without the flavours ``q`` names: "דוריטוס בטעם חמוץ" is
    the plain "דוריטוס חמוץ חריף", not another flavour of it."""
    words = sorted(
        {t for t in normalize_query(q).split(" ") if _HEBREW_WORD.fullmatch(t)},
        key=lambda w: (-len(w), w),
    )
    if not words:
        return _ALT_FLAVOUR
    asked = "|".join(regex_escape(w) for w in words)
    return f"(^|[^א-ת])ב?טעם[ +-]+(?!טבעי|(?:{asked})($|[^א-ת]))[א-ת]"


_PACK_FIT_COUNTS = (4, 6, 12, 24)
_MULTI_PACK = _PACK_MARKERS + r"|\s[0-9]{1,2}($|\s\|)"
"""A multi-pack in any spelling: "6*500", "שישייה", "מי עדן 6"."""
_PACK_COUNT_WORDS = {6: "שישי", 4: "רביעי"}


def _pack_fit_sql(i: int, pat: QueryPatterns, params: dict[str, object]) -> str:
    """TRUE for a pack of k bottles of the size written in ``q`` ("מי עדן 6" filed as
    9 L, "נביעות" 9 L spelled "6*1.5ל" elsewhere, for "מים מינרלים 1.5 ליטר"): its size
    is k bottles and a spelling of it names the count k. A store without the single
    bottle sells six of them in it; a 6 x 500 ml pack (3 L, no "2" count) never fits."""
    hint = pat.hint
    if (
        hint is None
        or hint.dim != "v"
        or not pat.hint_in_q
        or pat.amount is None
        or not _BOTTLE_ML[0] <= hint.value <= _BOTTLE_ML[1]
    ):
        return "FALSE"
    arms: list[str] = []
    # Only packs the amount fills: six bottles buy a six-pack, one bottle never does.
    for k in (k for k in _PACK_FIT_COUNTS if pat.amount >= k * hint.value * 0.99):
        params[f"pk{i}_{k}"] = hint.value * k
        count = (
            f"(^|[^0-9.]){k}\\s*[*xX×]\\s*[0-9]|[0-9]\\s*[*xX×]\\s*{k}($|[^0-9.])"
            f"|\\s{k}($|\\s\\|)"
        )
        if k in _PACK_COUNT_WORDS:
            count += "|" + _PACK_COUNT_WORDS[k]
        params[f"pc{i}_{k}"] = count
        arms.append(
            f"(abs(({_SIZE_SQL}) - :pk{i}_{k}) <= 0.01 * :pk{i}_{k}"
            f" AND (p.name_he || ' | ' || coalesce(p.alt_names, '')) ~ :pc{i}_{k})"
        )
    if not arms:
        return "FALSE"
    return f"(NOT p.is_weighted AND ({_DIM_SQL}) = 'v' AND ({' OR '.join(arms)}))"


def _amount_bad_sql(i: int, pat: QueryPatterns) -> str:
    """1 for a packaged product that would take more than :data:`MAX_AMOUNT_PACKS` packs
    of the amount asked for (or is that many times bigger, or of unknown size or another
    dimension), else 0; a weighed product always fits. Only for an amount
    ("500 גרם" of salmon), never for a size written in ``q``: five 100 g smoked salmon
    packs are not 500 g of salmon where a store weighs fillets."""
    if pat.hint is None or pat.hint.dim not in ("m", "v") or pat.hint_in_q:
        return "0"
    # A pack of unknown size or of another dimension (a unit, for grams) cannot be
    # shown to fit the amount either.
    return f"""CASE WHEN p.is_weighted THEN 0
                    WHEN ({_DIM_SQL}) IS DISTINCT FROM :hd{i} OR ({_SIZE_SQL}) IS NULL
                         OR ({_SIZE_SQL}) <= 0 THEN 1
                    WHEN abs(ln(({_SIZE_SQL})::float8 / :hv{i}))
                         > ln({MAX_AMOUNT_PACKS}::float8) + 1e-6 THEN 1
                    ELSE 0 END"""


def _item_sql(i: int, pat: QueryPatterns, params: dict[str, object]) -> tuple[str, str]:
    """CTEs and final SELECT of item ``i``; binds its patterns into ``params``."""
    like = "ILIKE" if pat.case_insensitive else "LIKE"
    rx = "~*" if pat.case_insensitive else "~"
    name_conds: list[str] = []
    alt_conds: list[str] = []
    for j, (like_pat, tok_rx) in enumerate(zip(pat.likes, pat.tokens, strict=True)):
        params[f"l{i}_{j}"] = like_pat
        params[f"t{i}_{j}"] = tok_rx
        for col, out in (("p.name_he", name_conds), ("p.alt_names", alt_conds)):
            out.append(f"{col} {like} :l{i}_{j} ESCAPE '\\'")
            out.append(f"{col} {rx} :t{i}_{j}")
    params[f"e{i}"] = pat.exact
    params[f"s{i}"] = pat.prefix
    params[f"h{i}"] = pat.head
    params[f"c{i}"] = pat.phrase
    name_all = "(" + " AND ".join(name_conds) + ")"
    # Another chain's spelling (``alt_names``) has every word the stored name lacks
    # ("נוטרילון שלב 1" for "תרכובת מזון לתינוקות"): such a product matches in bucket 3
    # (the phrase in a spelling) or 4, never ahead of a name that has the words.
    conds = [f"({name_all} OR (" + " AND ".join(alt_conds) + "))"]
    # The fewest words a single spelling adds to ``q`` (NULL: no spelling has them
    # all): "שוקולד חלב סלים דליס" (0) is the item, "חטיף דגנים סלים דליס שוקולד חלב
    # ואגוזי לוז" (4) a topping bar that only shares the words.
    spelling_has = " AND ".join(f"sp {rx} :t{i}_{j}" for j in range(len(pat.tokens)))
    alt_extra = f"""CASE WHEN coalesce({name_all}, FALSE) THEN 0 ELSE (
                   SELECT min(array_length(regexp_split_to_array(btrim(sp), '\\s+'), 1))
                          - {len(pat.tokens)}
                   FROM regexp_split_to_table(p.alt_names, '\\s\\|\\s') AS sp
                   WHERE {spelling_has}) END"""
    if pat.exclude is not None:
        params[f"x{i}"] = pat.exclude
        conds.append(f"p.name_he !~* :x{i}")
    demoted = "FALSE"
    if pat.demote is not None:
        params[f"d{i}"] = pat.demote
        demoted = f"(p.name_he ~* :d{i})"
    if pat.hidden_packs:
        # A six-pack whose name hides the count (9 L of cola) is no single item.
        params[f"hp{i}"] = sorted(HIDDEN_PACK_ML)
        demoted = (
            f"({demoted} OR coalesce(NOT p.is_weighted AND ({_DIM_SQL}) = 'v'"
            f" AND round(({_SIZE_SQL})::numeric) = ANY(:hp{i}), FALSE))"
        )
    if not {"טעם", "בטעם"} & set(pat.q.split(" ")):
        # A flavour only another chain spells out ("נביעות+ מים מינרליים" is
        # "נביעות+טעם תפוח 1.5 ליטר" elsewhere); "בטעם טבעי" is the plain one.
        params[f"fl{i}"] = alt_flavour_regex(pat.q)
        demoted = f"({demoted} OR coalesce(p.alt_names ~ :fl{i}, FALSE))"
    hint_dist = _hint_sql(i, pat, params)
    # A volume ("1.5 ליטר" of cola) prefers a bottle of that size when it is sold at
    # half as many stores as the most widely sold one; a rare size never wins. Not for
    # weights: 750 g of bread is the common loaf, not a rare 750 g rye.
    amount_key = (
        "amount_fit DESC,"
        if pat.hint is not None and pat.hint.dim == "v" and not pat.hint_in_q
        else ""
    )
    ref_filter = (
        f"WHERE bucket <= {MULTI_WORD_REF_MAX_BUCKET}" if pat.multi_word else ""
    )
    # A weight asked for ("500 גרם" of salmon) is also met by a weighed product that
    # only has the phrase inside its name ("פילה סלמון טרי").
    weighed_ok = (
        "TRUE"
        if pat.hint is not None and pat.hint.dim == "m" and not pat.hint_in_q
        else "FALSE"
    )
    # A size written in ``q`` ("מים מינרלים 1.5 ליטר") is what the family buys: a
    # substitute of that size comes before a name closer to ``q`` in another size, a
    # single of another size (two 1 L bottles) before a multi-pack of smaller ones (6 x
    # 500 ml); either may have the phrase after a brand ("נביעות+ מים מינרליים" 1.5 L).
    sized_q = pat.hint is not None and pat.hint.dim is not None and pat.hint_in_q
    fits = f"(o.hint_dist <= {AMOUNT_CLOSE} OR o.pack_fit)"
    size_miss = (
        f"CASE WHEN {fits} THEN 0 WHEN o.multi THEN 2 ELSE 1 END" if sized_q else "0"
    )
    # Only a phrase of two words or more may sit after a brand ("חלב" anywhere in a
    # name is "ת.חלב דבש", a body lotion).
    sized_ok = f"({fits} OR NOT o.multi)" if sized_q and pat.multi_word else "FALSE"
    multi = "FALSE"
    if sized_q:
        params[f"mp{i}"] = _MULTI_PACK
        multi = f"((p.name_he || ' | ' || coalesce(p.alt_names, '')) ~ :mp{i})"
    if pat.hint is not None and pat.hint.dim is not None:
        target = f"CAST(:hd{i} AS text) AS tdim, CAST(:hv{i} AS float8) AS tsize"
        size_distance = "o.hint_dist"
    else:
        target = "r.dim AS tdim, r.size::float8 AS tsize"
        size_distance = f"""CASE WHEN o.dim = r.dim AND o.size > 0 AND r.size > 0
                        THEN round(abs(ln(o.size / r.size)), 1)
                        ELSE {UNKNOWN_SIZE_DISTANCE} END"""
        if pat.hint is not None:
            size_distance = "o.hint_dist"
    ctes = f"""
    cand{i} AS MATERIALIZED (
        SELECT p.barcode, p.chain_id, p.name_he,
               CASE WHEN NOT {name_all} THEN
                        CASE WHEN ({alt_extra}) IS NOT NULL THEN 3 ELSE 4 END
                    WHEN p.name_he {rx} :e{i} THEN 0
                    WHEN p.name_he {rx} :s{i} THEN 1
                    WHEN p.name_he {rx} :h{i} THEN 2
                    WHEN p.name_he {rx} :c{i} THEN 3
                    ELSE 4 END AS bucket,
               {demoted} AS demoted,
               {_DIM_SQL} AS dim,
               {_SIZE_SQL} AS size,
               {hint_dist} AS hint_dist,
               {_amount_bad_sql(i, pat)} AS amount_bad,
               p.is_weighted AS weighed,
               NOT coalesce({name_all}, FALSE) AS alt_only,
               coalesce({alt_extra}, {UNKNOWN_SIZE_DISTANCE}) AS alt_extra,
               {_pack_fit_sql(i, pat, params)} AS pack_fit,
               {multi} AS multi,
               {_NORM_SQL} AS norm
        FROM products p
        WHERE {" AND ".join(conds)}
    ),
    offers{i} AS MATERIALIZED (
        SELECT cp.store_id, c.barcode, cp.price, c.bucket, c.demoted, c.dim, c.size,
               c.hint_dist, c.amount_bad, c.weighed, c.name_he, c.norm, c.pack_fit,
               c.alt_only, c.alt_extra, c.multi,
               {"c.hint_dist" if pat.hint_in_q else f"(c.hint_dist >= {UNKNOWN_SIZE_DISTANCE})::int"} AS hint_ref,
               cp.store_id = ANY(:ids) AS in_range
        FROM cand{i} c
        JOIN current_prices cp ON cp.barcode = c.barcode
        JOIN stores s ON s.id = cp.store_id
        WHERE cp.store_id = ANY(:ref_ids)
          AND (c.chain_id IS NULL OR c.chain_id = s.chain_id)
          AND cp.price >= :min_price
    ),
    ref{i} AS MATERIALIZED (
        SELECT barcode, bucket, dim, size, med
        FROM (
            SELECT w.*,
                   sum(w.n) OVER grp AS dim_n,
                   min(w.unit_price) OVER grp AS min_unit_price
            FROM (
                SELECT g.*,
                       g.wn * {WIDE_DEN} >= max(g.wn) OVER (PARTITION BY g.tier, g.demoted)
                                            * {WIDE_NUM} AS wide,
                       g.hint_dist <= {AMOUNT_CLOSE}
                           AND g.sn * 2 >= max(g.sn) OVER (PARTITION BY g.tier, g.demoted)
                           AS amount_fit,
                       CASE WHEN g.size > 0 THEN g.med / g.size::float8 END AS unit_price
                FROM (
                    SELECT t.*,
                           sum(t.n) OVER (PARTITION BY t.norm, t.dim, t.size, t.tier,
                                                       t.demoted) AS wn,
                           -- Stores per pack size, whatever the name: 1.5 L bottles
                           -- under several names add up against the 1 L one.
                           sum(t.n) OVER (PARTITION BY t.tier, t.demoted, t.dim, t.size)
                               AS sn
                    FROM (
                    -- A name that is exactly ``q`` leads only when it is sold at half as
                    -- many stores as the most widely sold match: a bare "קוקה קולה" 150 ml
                    -- at one online store, or a "ביסלי" bag at few, is not the item.
                    SELECT k.*,
                           CASE WHEN k.raw_tier = 0
                                     AND k.wn0 * 2 < max(CASE WHEN k.raw_tier <= 1
                                                              THEN k.wn0 END)
                                                     OVER (PARTITION BY k.demoted)
                                THEN 1 ELSE k.raw_tier END AS tier
                    FROM (
                    SELECT h.*,
                           sum(h.n) OVER (PARTITION BY h.norm, h.dim, h.size, h.raw_tier,
                                                       h.demoted) AS wn0
                    FROM (
                        SELECT barcode, bucket,
                               CASE WHEN bucket = 0 THEN 0
                                    WHEN bucket <= 2 THEN 1
                                    ELSE bucket END AS raw_tier,
                               demoted, hint_ref, hint_dist, amount_bad, dim, size,
                               name_he, norm, alt_extra,
                               count(*) AS n,
                               percentile_cont(0.5) WITHIN GROUP (ORDER BY price) AS med
                        FROM offers{i}
                        {ref_filter}
                        GROUP BY barcode, bucket, demoted, hint_ref, hint_dist, amount_bad,
                                 dim, size, name_he, norm, alt_extra
                    ) h
                    ) k
                    ) t
                ) g
            ) w
            WINDOW grp AS (PARTITION BY w.tier, w.demoted, w.wide, w.dim)
        ) r
        ORDER BY amount_bad, tier, demoted, hint_ref, alt_extra,
                 {amount_key} wide DESC, dim_n DESC,
                 wn DESC,
                 (unit_price <= min_unit_price * {UNIT_PRICE_BAND}) DESC NULLS LAST,
                 bucket, med, n DESC, name_he NULLS LAST, barcode
        LIMIT 1
    ),
    unit{i} AS MATERIALIZED (
        -- The store's median price per g / ml / unit of what matches the item.
        SELECT store_id, dim,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY price / size::float8) AS mu
        FROM offers{i}
        WHERE in_range AND size > 0
        GROUP BY store_id, dim
    ),
    ranked{i} AS (
        SELECT o.store_id, o.barcode, o.price, o.exact, o.tdim, o.tsize, o.demoted,
               o.alt_only,
               rank() OVER (PARTITION BY o.store_id
                            ORDER BY o.exact DESC, o.demoted, o.amount_bad, o.size_miss,
                                     o.ref_pricey, o.tier, o.alt_only, o.alt_extra,
                                     o.pricey, o.size_distance) AS rk,
               row_number() OVER (PARTITION BY o.store_id
                                  ORDER BY o.exact DESC, o.demoted, o.amount_bad,
                                           o.size_miss, o.ref_pricey, o.tier, o.alt_only,
                                           o.alt_extra, o.pricey,
                                           o.size_distance, o.price, o.barcode) AS rn
        FROM (
            SELECT o.*, (o.barcode = r.barcode) AS exact, {target},
                   {size_miss} AS size_miss,
                   -- "starts with the phrase" and "starts with the first word" rank
                   -- alike: "ביצים 18 יח L" vs "30 ביצים L" is a question of size.
                   CASE WHEN o.bucket = 2 THEN 1 ELSE o.bucket END AS tier,
                   {size_distance} AS size_distance,
                   -- A premium jar far above what the store charges for the item.
                   COALESCE(o.size > 0
                            AND o.price / o.size::float8 > u.mu * {PRICEY_FACTOR},
                            FALSE) AS pricey,
                   -- Weighed and far dearer per kg than the reference: a deli
                   -- salmon at 225 per kg where the store weighs fillets at 70. (A
                   -- small pack is dearer per kg by nature: only weighed goods.)
                   COALESCE(o.weighed AND o.dim = r.dim AND o.size > 0 AND r.size > 0
                            AND o.price / o.size::float8
                                > r.med / r.size::float8 * {REF_PRICEY_FACTOR},
                            FALSE) AS ref_pricey
            FROM offers{i} o CROSS JOIN ref{i} r
            LEFT JOIN unit{i} u ON u.store_id = o.store_id AND u.dim = o.dim
            WHERE o.in_range
              AND (o.barcode = r.barcode
                   OR o.bucket <= GREATEST(r.bucket, {pat.similar_bucket})
                   OR ({weighed_ok} AND o.weighed
                       AND o.bucket <= {WEIGHED_MAX_BUCKET})
                   OR ({sized_ok} AND o.bucket <= {MULTI_WORD_REF_MAX_BUCKET}))
        ) o
    )"""
    select = (
        f"SELECT {i} AS item, store_id, barcode, price, exact, tdim, tsize, demoted, "
        "alt_only "
        f"FROM ranked{i} WHERE rk = 1 AND rn <= :ties"
    )
    return ctes, select


def match_queries(
    session: Session,
    queries: Sequence[str],
    store_ids: Iterable[int],
    hints: Sequence[SizeHint | None] | None = None,
    ref_store_ids: Iterable[int] | None = None,
    few: Sequence[bool] | None = None,
) -> list[dict[int, list[Candidate]]]:
    """Per query (same order): ``store_id -> candidates`` (one when exact, else ties).

    Stores without any matching product are absent. ``queries`` must already be
    normalized; an empty one yields no candidates. ``hints``: per query, a pack size to
    prefer when the query names none (the item's amount). A store without a match is
    filled from the query without its pack word (:func:`pack_alternative`, single units,
    qty x N) or from a :data:`PHRASE_SYNONYMS` name. A query that still matches no store
    falls back to the first of its :func:`reduced_queries` that some store matches;
    those candidates are never ``exact``. ``ref_store_ids``: the stores the reference
    product is chosen among (default ``store_ids``; the caller passes a wider area so
    that a store's product does not change with the radius alone). ``few``: per query,
    the item asks for only a few (:func:`query_patterns`).
    """
    ids = sorted(set(store_ids))
    if not ids:
        return [{} for _ in queries]
    ref_ids = sorted(set(ids) | set(ref_store_ids or ()))
    hint_of = list(hints) if hints is not None else [None] * len(queries)
    few_of = list(few) if few is not None else [False] * len(queries)
    queries = [without_containers(q) for q in queries]
    # "קולה" is matched as "קוקה קולה" first; the words as typed only fill stores.
    preferred = [preferred_query(q) for q in queries]
    primary = [p or q for p, q in zip(preferred, queries, strict=True)]
    patterns: list[QueryPatterns | None] = [
        query_patterns(q, hint=h, few=f)
        for q, h, f in zip(primary, hint_of, few_of, strict=True)
    ]
    # Alternatives that fill single stores: (query index, qty factor).
    alt_of: list[tuple[int, int]] = []
    for index, q in enumerate(primary):
        pack = pack_alternative(q)
        if pack is not None:
            alt_of.append((index, pack[1]))
            patterns.append(
                query_patterns(pack[0], single_units=True, hint=hint_of[index])
            )
        others = synonym_alternatives(q)
        if preferred[index] is not None:
            others.append(queries[index])
        for other in others:
            alt_of.append((index, 1))
            patterns.append(
                query_patterns(other, hint=hint_of[index], few=few_of[index])
            )
    found = _run(session, patterns, ids, ref_ids)
    result = found[: len(queries)]
    for (index, factor), alt in zip(alt_of, found[len(queries) :], strict=True):
        for store_id, candidates in alt.items():
            own = result[index].get(store_id)
            if own and not (
                all((c.variant or c.alt_only) and not c.exact for c in own)
                and not any(c.variant or c.alt_only for c in candidates)
            ):
                continue
            # No match at the store, or only a variant ("קולה זירו") where the other
            # name finds the plain product ("קוקה-קולה בקבוק 1.5").
            result[index][store_id] = [_fallback(c, factor) for c in candidates]

    retry: list[tuple[int, int]] = []
    reduced: list[QueryPatterns | None] = []
    for index, q in enumerate(queries):
        if result[index]:
            continue
        for query, factor in reduced_queries(q):
            retry.append((index, factor))
            reduced.append(
                query_patterns(
                    query,
                    single_units=factor > 1,
                    hint=hint_of[index],
                    few=few_of[index] and factor == 1,
                )
            )
    if not retry:
        return result
    for (index, factor), hits in zip(
        retry, _run(session, reduced, ids, ref_ids), strict=True
    ):
        if result[index] or not hits:
            continue
        result[index] = {
            store_id: [_fallback(c, factor) for c in candidates]
            for store_id, candidates in hits.items()
        }
    return result


def _fallback(cand: Candidate, factor: int) -> Candidate:
    return Candidate(
        cand.barcode,
        cand.price,
        exact=False,
        qty_factor=factor,
        target_dim=cand.target_dim,
        target_size=cand.target_size,
        variant=cand.variant,
        alt_only=cand.alt_only,
    )


def _run(
    session: Session,
    patterns: Sequence[QueryPatterns | None],
    ids: list[int],
    ref_ids: list[int] | None = None,
) -> list[dict[int, list[Candidate]]]:
    """One SQL statement per :data:`MAX_BLOCKS` patterns (None yields no candidates).

    Candidates are returned for ``ids`` only; the reference is chosen over ``ref_ids``
    (a superset, default ``ids``)."""
    result: list[dict[int, list[Candidate]]] = [{} for _ in patterns]
    todo = [(i, pat) for i, pat in enumerate(patterns) if pat is not None]
    for start in range(0, len(todo), MAX_BLOCKS):
        params: dict[str, object] = {
            "ids": ids,
            "ref_ids": ids if ref_ids is None else ref_ids,
            "ties": MAX_TIES,
            "min_price": MIN_ITEM_PRICE,
        }
        ctes: list[str] = []
        selects: list[str] = []
        for i, pat in todo[start : start + MAX_BLOCKS]:
            cte, sel = _item_sql(i, pat, params)
            ctes.append(cte)
            selects.append(sel)
        sql = "WITH" + ",".join(ctes) + "\n" + "\nUNION ALL\n".join(selects)
        rows = session.execute(text(sql), params)
        for item, store_id, barcode, price, exact, tdim, tsize, demoted, alt in rows:
            result[item].setdefault(int(store_id), []).append(
                Candidate(
                    barcode=barcode,
                    price=price,
                    exact=bool(exact),
                    target_dim=tdim,
                    target_size=None if tsize is None else float(tsize),
                    variant=bool(demoted),
                    alt_only=bool(alt),
                )
            )
    return result


__all__ = [
    "DEMOTED_WORDS",
    "EXCLUDED_WORDS",
    "MAX_BOTTLE_ML",
    "MAX_TIES",
    "PACK_WORDS",
    "Candidate",
    "ProductShape",
    "QueryPatterns",
    "SizeHint",
    "head_index",
    "match_queries",
    "names_pack",
    "non_product_regex",
    "pack_alternative",
    "preferred_query",
    "pack_count",
    "product_shape",
    "query_patterns",
    "reduced_queries",
    "regex_escape",
    "split_size",
    "synonym_alternatives",
    "token_forms",
    "word_forms",
]
