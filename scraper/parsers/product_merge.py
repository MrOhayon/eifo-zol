"""Which name, manufacturer and pack size a product keeps when chains disagree.

One barcode is published by up to six chains, each with its own spelling. Rami Levy,
Yayno Bitan / Carrefour and Yohananof cut ``ItemName`` at :data:`CUT_WIDTH` characters
("דוריטוס בטעם חמוץ חר", "פסטה מסולסלים אסם 50"), and the pack size fields are often
wrong (Rami Levy "סוכר חום שקית 1 ק\\"ג" published as 1 ליטר, Mahsani "רסק עגבניות 70
גרם" as 1 קילוגרם). ``products`` holds one row per barcode and no per-chain copy, so
these rules decide, for each incoming record, whether it improves the stored row. They
are applied on every price file load (:meth:`scraper.parsers.load.Loader.load_prices`),
so existing rows improve as files arrive, without a migration or a backfill job.

Every rule is *monotone*: a value is replaced only by one that is strictly better by a
fixed test, and the replacement can never be undone by the value it replaced. Loading
the same files again writes nothing, and the chains do not flap the row every hour.

Name (:func:`better_name`), global barcodes only (an ``int:`` code is one chain's own
code, and Mahsani stores reuse internal codes for different products):

* a placeholder name (NULL, under 3 characters, no letter) takes any real name;
* a name cut at :data:`CUT_WIDTH` characters (or one shorter: cut on a space, which the
  parser strips) takes a longer spelling that keeps every whole word of it (whole words,
  as the basket matcher reads them; "בטעם" may go when the flavour after it stays), whose
  cut last word starts a word or number of the new spelling, whose written size does not
  contradict the pack size, and that is at most :data:`MAX_NAME_LENGTH` long.
  "פסטה מסולסלים אסם 50" -> "פסטה מסולסלים 500גרם אסם", "אורז תאילנדי 1 ק\\"ג ס" ->
  "אורז תאילנדי סוגת 1 ק\\"ג" and "דוריטוס בטעם חמוץ חר" -> "דוריטוס חמוץ חריף 70 גרם"
  are taken; "טונה ריו מרה בשמן זי" -> "טונה ריו שמן זית לימ65*3" is refused ("מרה" and
  "בשמן" would be lost). Requiring the words keeps the free-text basket from losing a
  match when a name is replaced.

"Whole word" treats letters and digits glued together as two words, as the basket
matcher does: "ליגורי פסטה ניוקי סר" -> "פסטה ניוקי סרדי500ליגורי" keeps "ליגורי",
"סודה למון ליים 275 מ" -> "סודה נגיעות למון ליים275" keeps "275".

A full name never changes again, so which longer spelling wins depends on which chain's
file is loaded first after the cut one. The words of the other spellings are not lost:
``alt_names`` (:func:`merge_alt_names`) keeps every relevant spelling that adds a word
the name lacks, the replaced cut name included ("בטעם" of "דוריטוס בטעם חמוץ חר").

A name cut inside a number ("גרביי אלגנט לגבר 40-", "תפוגן סטיק ציפס 8*1.", and at
other widths "לה קרמריה שוקולד בלגי 1." when the pack is 1.4 ליטר) is stored without
that number and ends in "…" (:func:`clean_cut_name`); it still counts as cut.

Manufacturer (:func:`better_manufacturer`): a missing value is filled; a value cut at
:data:`CUT_WIDTH` ("א.ב. אברהם ביטון בע\\"") takes a longer value that starts with it;
a value with a stray trailing separator ("... ס.ל.יו. ,") takes the same value without
it.

Pack size (:func:`merge_size`), for products that are not sold by weight: the stored
size stays while it agrees with an explicit size in the product's name ("70 גרם",
"1 ק\\"ג", "12 יח"); otherwise the incoming size is taken when it agrees, and failing
both, the name's own size when the name states exactly one (and no multi-pack such as
"4*160"). When the product's name states no size, another chain's spelling that states
one ("ביצי חופש 12יח L") replaces only a placeholder size, or a smaller size when the
record is self-consistent: its own name states the whole pack, multi-packs included
("טונה בשמן זית3*80ג", "שלישיות 80 גרם", "6*1.5ל"), and agrees with its own Quantity
(Rami Levy 168 גרם for a 3 x 80 g tuna pack that five chains publish as 240 גרם; see
:func:`_self_consistent_growth`). That rule only grows a size, so it settles in any load
order and cannot flap. A missing size, a size of 0
or a placeholder (exactly 1 יחידות / 1 קילוגרם / 1 ליטר, which several chains publish
for any pack) is replaced by a real one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

__all__ = [
    "ALT_NAMES_MAX",
    "ALT_NAMES_SEPARATOR",
    "CUT_WIDTH",
    "ELLIPSIS",
    "MAX_NAME_LENGTH",
    "ProductRow",
    "better_manufacturer",
    "better_name",
    "clean_cut_name",
    "is_weak_name",
    "merge_alt_names",
    "merge_product",
    "merge_size",
    "name_sizes",
]

CUT_WIDTH = 20
"""The width at which Rami Levy, Yayno Bitan / Carrefour and Yohananof cut names."""
MAX_NAME_LENGTH = 80
"""A longer spelling than this is never taken (descriptions, not names)."""
ELLIPSIS = "…"
"""Ends a stored name whose cut number was removed (:func:`clean_cut_name`)."""
ALT_NAMES_SEPARATOR = " | "
"""Between two spellings in ``products.alt_names``. It holds spaces and a non-word mark,
so a phrase written with whitespace between its words never spans two spellings."""
ALT_NAMES_MAX = 300
"""``products.alt_names`` never grows past this many characters."""

_LETTER = "A-Za-zא-ת"
_HAS_LETTER = re.compile(f"[{_LETTER}]")
_HAS_WORD_CHAR = re.compile(f"[0-9{_LETTER}]")
_TRAILING_MARKS = re.compile(r"(?:[*`]+|\s+[-.,;]+)+$")
_MANUFACTURER_JUNK = re.compile(r"[\s,;\-*`]+$")
_QUOTES = str.maketrans({"״": '"', "׳": "'", "`": "'"})

_UNIT_GRAM = "גרם"
_UNIT_KG = "קילוגרם"
_UNIT_ML = "מיליליטר"
_UNIT_LITER = "ליטר"
_UNIT_COUNT = "יחידות"
_DIMENSION: dict[str, tuple[str, Decimal]] = {
    _UNIT_GRAM: ("g", Decimal(1)),
    _UNIT_KG: ("g", Decimal(1000)),
    _UNIT_ML: ("ml", Decimal(1)),
    _UNIT_LITER: ("ml", Decimal(1000)),
    _UNIT_COUNT: ("unit", Decimal(1)),
}
"""``products.unit_type`` label -> (dimension, factor to the dimension's base)."""

# "<number><optional space><unit word>" in a name. The unit must not run on into a
# Hebrew or Latin word ("2 לחמניות" is not 2 liters), and a number glued to a "*"/"x"
# multiplier is a multi-pack (handled by _PACK).
_NAME_UNITS: tuple[tuple[str, str], ...] = (
    ('ק"ג', _UNIT_KG),
    ("ק'ג", _UNIT_KG),
    ("קג", _UNIT_KG),
    ("קילוגרם", _UNIT_KG),
    ("קילו", _UNIT_KG),
    ("גרם", _UNIT_GRAM),
    ("גר'", _UNIT_GRAM),
    ("גר", _UNIT_GRAM),
    ("ג'", _UNIT_GRAM),
    ("ג", _UNIT_GRAM),
    ('מ"ל', _UNIT_ML),
    ("מ'ל", _UNIT_ML),
    ("מל", _UNIT_ML),
    ("מיליליטר", _UNIT_ML),
    ("ליטר", _UNIT_LITER),
    ("ל'", _UNIT_LITER),
    ("ל", _UNIT_LITER),
    ("יחידות", _UNIT_COUNT),
    ("יחידה", _UNIT_COUNT),
    ("יח'", _UNIT_COUNT),
    ("יח", _UNIT_COUNT),
)
_UNIT_BY_WORD = dict(_NAME_UNITS)
_SIZE = re.compile(
    r"(?<![0-9.,*xX×+])(\d+(?:\.\d+)?)\s?("
    + "|".join(re.escape(word) for word, _ in sorted(_NAME_UNITS, key=lambda u: -len(u[0])))
    + rf")(?![{_LETTER}])"
)
_PACK = re.compile(r"\d\s*[*xX×]\s*\d|מארז|רביעי|שלישי|שישי|זוג")
"""A multi-pack marker: "4*160ג", "3X65", "6 x 1.5", "מארז", "רביעייה", "שישייה"."""

_TOLERANCE = Decimal("0.02")
_FLAVOUR_WORDS = frozenset({"בטעם", "טעם"})
"""Words a longer spelling may leave out when it keeps the flavour that follows them."""


def _norm(text: str) -> str:
    return " ".join(text.translate(_QUOTES).replace("''", '"').split())


def is_weak_name(name: str | None) -> bool:
    """A placeholder name: NULL, shorter than 3 characters, or without any letter."""
    return name is None or len(name) < 3 or not _HAS_LETTER.search(name)


_CUT_NUMBER_TAIL = re.compile(r"\s+\(?[0-9][0-9.,*xX×/+-]*[-.]$")
"""The last word of a cut name when it is a number cut before its end: "40-" of
"40-46", "1." of "1.5", "8*1." of "8*1.5", "1-1." of "1-1.5", "(2." of "(2.5"."""


_CUT_DECIMAL_TAIL = re.compile(r"\s+([0-9]+)\.$")
"""A last word that is a whole number and a period: "1." of "1.4", at any width."""


def _cut_decimal(number: str, unit_qty: Decimal | None, unit_type: str | None) -> bool:
    """``number`` + "." is the cut start of the pack size: the size has a fraction and
    ``number`` is its whole part, in the size's unit or in the next larger one ("1." of
    1.40 ליטר; "1." of 1500 גרם, which is 1.5 ק"ג)."""
    if unit_qty is None or unit_qty <= 0:
        return False
    candidates = [unit_qty]
    if unit_type in (_UNIT_GRAM, _UNIT_ML):
        candidates.append(unit_qty / 1000)
    return any(
        value != value.to_integral_value() and int(value) == int(number) for value in candidates
    )


def clean_cut_name(
    name: str | None, unit_qty: Decimal | None = None, unit_type: str | None = None
) -> str | None:
    """``name`` without a number the chain's cut left behind.

    A name of exactly :data:`CUT_WIDTH` characters whose last word is a number cut
    after its "-" or "." ("גרביי אלגנט לגבר 40-", "תפוגן סטיק ציפס 8*1.", "דזיטול מחטא
    בגדים 1.") is stored without that word and ends in :data:`ELLIPSIS`: "40-" or
    "8*1" would read as a size the product does not have. The ellipsis keeps the fact
    that the name is cut, so :func:`better_name` still takes a fuller spelling later.

    Some chains cut at other widths (Shufersal "לה קרמריה שוקולד בלגי 1." of 1.4 ליטר,
    Victory "... צבעוניים אדום 2." of 2.5 ליטר, Yohananof "ציפס זיג זג קפוא 1." whose
    double space the parser collapses). At any other length a last word "<number>." is
    cut only when the pack size proves it (:func:`_cut_decimal`); "וודקה ... 700." (700
    מ"ל) and "צלעות מוכשר מס 2." keep their number. Any other name is returned
    unchanged; applying it twice changes nothing.
    """
    if name is None:
        return name
    if len(name) == CUT_WIDTH:
        match = _CUT_NUMBER_TAIL.search(name)
    else:
        match = _CUT_DECIMAL_TAIL.search(name)
        if match is not None and not _cut_decimal(match.group(1), unit_qty, unit_type):
            match = None
    if match is None:
        return name
    head = name[: match.start()].rstrip()
    if not _HAS_LETTER.search(head):
        return name
    return head + ELLIPSIS


def _is_cut(name: str) -> bool:
    """A stored name that may be the start of a longer spelling: cut at
    :data:`CUT_WIDTH` (or one shorter: cut on a space, which the parser strips), or
    already cleaned by :func:`clean_cut_name`."""
    return len(name) in (CUT_WIDTH, CUT_WIDTH - 1) or name.endswith(ELLIPSIS)


def _starts_word(text: str, prefix: str) -> bool:
    """Some word of ``text`` starts with ``prefix`` (a cut last word)."""
    return re.search(rf"(?<![{_LETTER}]){re.escape(prefix)}", text, flags=re.IGNORECASE) is not None


def _has_word(text: str, word: str) -> bool:
    """``word`` occurs in ``text`` as a whole word, the way the basket matcher reads it:
    an all-digit word needs non-digits around it ("12" in "12יח"), any other word needs
    non-letters around it. Latin letters match case-insensitively."""
    if word.isdigit():
        pattern = rf"(?<![0-9]){word}(?![0-9])"
    else:
        pattern = rf"(?<![{_LETTER}]){re.escape(word)}(?![{_LETTER}])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


@dataclass(frozen=True, slots=True)
class _Size:
    dimension: str
    base: Decimal
    quantity: Decimal
    unit_type: str


def _size(quantity: Decimal | None, unit_type: str | None) -> _Size | None:
    if quantity is None or quantity <= 0 or unit_type not in _DIMENSION:
        return None
    dimension, factor = _DIMENSION[unit_type]
    return _Size(dimension, quantity * factor, quantity, unit_type)


def name_sizes(name: str | None) -> tuple[list[tuple[Decimal, str]], bool]:
    """``([(quantity, unit_type), ...], multi_pack)``: the explicit sizes written in a
    name ("70 גרם" -> 70 גרם, "1 ק\\"ג" -> 1 קילוגרם, "12יח" -> 12 יחידות) and whether
    the name marks a multi-pack. Latin "L"/"M" (egg sizes) are never units. In a name
    cut at :data:`CUT_WIDTH`, a one- or two-letter unit at the very end may be the
    start of another word ("24 ג" of "24 גלילים") and is not read."""
    if not name:
        return [], False
    text = _norm(name)
    cut = len(name) == CUT_WIDTH
    sizes = []
    for match in _SIZE.finditer(text):
        number, word = match.groups()
        if cut and match.end() == len(text) and len(word.strip("'\"")) <= 2:
            continue
        quantity = Decimal(number)
        if quantity > 0:
            sizes.append((quantity, _UNIT_BY_WORD[word]))
    return sizes, _PACK.search(text) is not None


_UNIT_ALTERNATION = "|".join(
    re.escape(word) for word, _ in sorted(_NAME_UNITS, key=lambda u: -len(u[0]))
)
_NUMBER = r"\d+(?:\.\d+)?"
# "3*80ג", "4 X 160 גרם", "6x1.5 ליטר" (count first) and "40ג*6", "65*3" (size first).
_COUNT_TIMES_SIZE = re.compile(
    rf"(?<![0-9.])(\d+)\s*[*xX×]\s*({_NUMBER})\s?({_UNIT_ALTERNATION})?(?![0-9{_LETTER}])"
)
_SIZE_TIMES_COUNT = re.compile(
    rf"(?<![0-9.])({_NUMBER})\s?({_UNIT_ALTERNATION})\s*[*xX×]\s*(\d+)(?![0-9.])"
)
_PACK_WORD_COUNTS = (("שלישי", 3), ("רביעי", 4), ("שישי", 6), ("זוג", 2))
"""Multi-pack words whose count is known: "שלישיות 80 גרם" is 3 x 80 גרם."""


def _pack_total(name: str | None, unit_type: str | None) -> _Size | None:
    """The whole pack size a record's own name states, or ``None``.

    One explicit size outside a multi-pack ("סוכר 1 ק\\"ג"), or a multi-pack written as
    count x size ("טונה בשמן זית3*80ג" -> 240 גרם, "במבה 40ג*6" -> 240 גרם,
    "ריו מארה טונה בשמן זית שלישיות 80 גרם" -> 240 גרם). A multiplier without a unit
    ("לימ65*3") takes ``unit_type``, the record's own unit. Anything ambiguous (two
    multipliers, a pack word with two sizes, "מארז" without a count) gives ``None``.
    """
    if not name:
        return None
    text = _norm(name)
    found, multi = name_sizes(name)
    if not multi:
        sizes = {(s.dimension, s.base): s for q, u in found if (s := _size(q, u))}
        return next(iter(sizes.values())) if len(sizes) == 1 else None
    products: list[_Size] = []
    for match in _COUNT_TIMES_SIZE.finditer(text):
        count, quantity, word = match.groups()
        unit = _UNIT_BY_WORD[word] if word else unit_type
        size = _size(Decimal(count) * Decimal(quantity), unit)
        if size is not None:
            products.append(size)
    for match in _SIZE_TIMES_COUNT.finditer(text):
        quantity, word, count = match.groups()
        size = _size(Decimal(quantity) * Decimal(count), _UNIT_BY_WORD[word])
        if size is not None:
            products.append(size)
    if products:
        return products[0] if len(products) == 1 else None
    counts = {count for word, count in _PACK_WORD_COUNTS if word in text}
    if len(counts) == 1 and len(found) == 1:
        quantity, unit = found[0]
        return _size(quantity * counts.pop(), unit)
    return None


def _agrees(size: _Size | None, stated: list[_Size]) -> bool:
    if size is None:
        return False
    for other in stated:
        if other.dimension == size.dimension and abs(other.base - size.base) <= (
            _TOLERANCE * max(other.base, size.base)
        ):
            return True
    return False


def _contradicted(size: _Size, name: str | None) -> bool:
    """True when ``name`` states sizes of ``size``'s dimension and none matches it."""
    found, multi = name_sizes(name)
    if multi:
        return False
    same = [s for q, u in found if (s := _size(q, u)) and s.dimension == size.dimension]
    return bool(same) and not _agrees(size, same)


def _is_placeholder_size(size: _Size | None) -> bool:
    """No size, or a size of exactly 1 יחידות / 1 קילוגרם / 1 ליטר: several chains
    publish these for any pack (Yohananof "1 יחידות" for a 3 x 65 g tuna pack, Victory
    "1 קילוגרם" for free-range eggs and for cigarettes)."""
    return size is None or (
        size.quantity == 1 and size.unit_type in (_UNIT_COUNT, _UNIT_KG, _UNIT_LITER)
    )


def _self_consistent_growth(
    old: _Size | None,
    new: _Size | None,
    stored_qty: Decimal | None,
    name: str | None,
    incoming_name: str | None,
    incoming_unit: str | None,
) -> bool:
    """True when another chain's record proves a larger pack than the stored size.

    The record's own name must state its whole pack (:func:`_pack_total`, multi-packs
    included: Shufersal "טונה בשמן זית3*80ג" with Quantity 240 גרם) and agree with the
    record's own Quantity; the product's name must state no size (else the name rules
    decide) and not carry the stored quantity as a bare number ("רוטב טריאקי אסם 290");
    the sizes must share a dimension. The stored size only ever grows by this rule, so
    two chains that publish different self-consistent sizes settle on the larger one in
    any load order and never flip the row back and forth. A placeholder result (exactly
    1 קילוגרם / 1 ליטר / 1 יחידות) is never taken, since the placeholder rule may replace
    it again.
    """
    if (
        old is None
        or new is None
        or not incoming_name
        or incoming_name == name
        or new.dimension != old.dimension
        or new.base <= old.base * (1 + _TOLERANCE)
        or _is_placeholder_size(new)
    ):
        return False
    if name:
        found, _ = name_sizes(name)
        if found or _pack_total(name, old.unit_type) is not None:
            return False
        if stored_qty is not None and stored_qty == stored_qty.to_integral_value():
            digits = str(int(stored_qty))
            text = _norm(name)
            if re.search(rf"(?<![0-9.]){digits}(?![0-9])", text):
                return False
            # A cut name ending in the start of the stored number ("פילטונה 16" for 160).
            tail = re.search(r"(?<![0-9.])(\d+)$", text)
            if len(name) == CUT_WIDTH and tail and digits.startswith(tail.group(1)):
                return False
    total = _pack_total(incoming_name, incoming_unit)
    return total is not None and _agrees(new, [total])


def merge_size(
    stored: tuple[Decimal | None, str | None] | None,
    incoming: tuple[Decimal | None, str | None],
    *,
    name: str | None,
    incoming_name: str | None = None,
    is_weighted: bool = False,
) -> tuple[Decimal | None, str | None]:
    """The ``(unit_qty, unit_type)`` a product keeps (see the module docstring).

    ``stored`` is ``None`` for a new product. ``name`` is the product's name after the
    name rule; ``incoming_name`` is the record's own spelling, used only when ``name``
    states no size.
    """
    new = _size(*incoming)
    stored_qty, stored_unit = incoming if stored is None else stored
    if stored is not None:
        # An empty size is filled from a later file; a size of 0 takes a real one.
        if stored_qty is None and incoming[0] is not None:
            stored_qty, stored_unit = incoming
        elif stored_unit is None:
            stored_unit = incoming[1]
        elif stored_qty is not None and stored_qty <= 0 and new is not None:
            stored_qty, stored_unit = incoming
    old = _size(stored_qty, stored_unit)
    if is_weighted:
        return stored_qty, stored_unit
    if _self_consistent_growth(old, new, stored_qty, name, incoming_name, incoming[1]):
        assert new is not None
        return new.quantity, new.unit_type

    found, multi = name_sizes(name)
    if not found and incoming_name and incoming_name != name:
        found, multi = name_sizes(incoming_name)
        evidence_from_incoming = True
    else:
        evidence_from_incoming = False
    stated = [s for q, u in found if (s := _size(q, u))]
    if stated and not multi:
        if _agrees(old, stated):
            return stored_qty, stored_unit
        if _agrees(new, stated):
            assert new is not None
            choice: tuple[Decimal | None, str | None] = (new.quantity, new.unit_type)
        elif len({(s.dimension, s.base) for s in stated}) == 1:
            choice = found[0]
        else:
            return stored_qty, stored_unit
        if evidence_from_incoming and not (
            _is_placeholder_size(old) and not _is_placeholder_size(_size(*choice))
        ):
            # Another chain's spelling only replaces a placeholder size (1 קילוגרם for
            # "12 יח" eggs) with a real one, so two chains that print different sizes
            # in their names cannot flip the row on every load.
            return stored_qty, stored_unit
        return choice
    # A size in a unit without a dimension here (מטרים, ס"מ) is a real size.
    replaceable = (
        old is None
        if stored_qty is None or stored_qty <= 0
        else (old is not None and _is_placeholder_size(old))
    )
    if replaceable and new is not None and not _is_placeholder_size(new):
        # Exactly 100 גרם / מיליליטר is often the per-100 reference amount leaking into
        # Quantity (Mahsani "שמן זית ... 1ליטר" as 100 מיליליטר): not a real size.
        reference = new.quantity == 100 and new.unit_type in (_UNIT_GRAM, _UNIT_ML)
        if not reference and not (name and _contradicted(new, name)):
            return new.quantity, new.unit_type
    return stored_qty, stored_unit


def _size_conflict(name: str, sizes: list[_Size]) -> bool:
    """``name`` states a size (outside a multi-pack) that matches none of ``sizes``."""
    found, multi = name_sizes(name)
    if multi or not sizes:
        return False
    for quantity, unit_type in found:
        stated = _size(quantity, unit_type)
        if stated is None:
            continue
        same_dimension = [s for s in sizes if s.dimension == stated.dimension]
        if same_dimension and not _agrees(stated, same_dimension):
            return True
    return False


def _cut_word_fits(cut: str, new: str) -> bool:
    """The cut last word of a stored name is consistent with ``new``.

    Its whole parts ("עגבניות" of "עגבניות+קרו") must be words of ``new``. The cut tail
    must start a number of ``new`` ("50" of "500גרם") or a word of ``new`` ("פלאפ" of
    "פלאפל"); a tail of one or two letters ("רמ", "חר") is too short to check, and a cut
    multi-pack word ("רביעיו") fits a spelling that writes the pack ("4*160ג").
    """
    parts = [part for part in re.split(f"[^0-9{_LETTER}]+", cut) if part]
    if not parts:
        return True
    *whole, tail = parts
    if not all(_has_word(new, part) for part in whole):
        return False
    if tail.isdigit():
        return re.search(rf"(?<![0-9]){tail}", new) is not None
    if len(tail) <= 2 or _starts_word(new, tail):
        return True
    return _PACK.match(tail) is not None and _PACK.search(new) is not None


def better_name(
    stored: str | None,
    incoming: str | None,
    *,
    sizes: tuple[tuple[Decimal | None, str | None], ...] = (),
) -> bool:
    """True when ``incoming`` should replace the stored global-barcode name.

    ``sizes`` are the known pack sizes (stored and incoming ``(unit_qty, unit_type)``);
    a spelling whose written size matches none of them is refused.
    """
    if incoming is None or is_weak_name(incoming):
        return False
    if is_weak_name(stored):
        return True
    assert stored is not None
    if not _is_cut(stored):
        return False
    old = _norm(stored)
    new = _norm(incoming)
    if len(new) <= len(old) or len(new) > MAX_NAME_LENGTH or new == old:
        return False
    words = _TRAILING_MARKS.sub("", old.removesuffix(ELLIPSIS)).split()
    if len(words) < 2:
        return False
    if len(stored) == CUT_WIDTH and not stored.endswith(ELLIPSIS):
        kept, cut = words[:-1], words[-1]
    else:
        # Cut on a space, which the parser strips: every word is whole.
        kept, cut = words, ""
    for index, word in enumerate(kept):
        if not _HAS_WORD_CHAR.search(word) or _has_word(new, word):
            continue
        if word in _FLAVOUR_WORDS and index + 1 < len(words):
            # "דוריטוס בטעם חמוץ חר" -> "דוריטוס חמוץ חריף 70 גרם": the flavour itself
            # must stay in the new spelling.
            following = words[index + 1]
            if index + 1 < len(kept) and _has_word(new, following):
                continue
            if index + 1 == len(kept) and _starts_word(new, following):
                continue
        return False
    if cut and not _cut_word_fits(cut, new):
        return False
    known = [s for q, u in sizes if (s := _size(q, u))]
    return not _size_conflict(new, known)


def better_manufacturer(stored: str | None, incoming: str | None) -> bool:
    """True when ``incoming`` should replace the stored manufacturer."""
    if incoming is None:
        return False
    if stored is None:
        return True
    old, new = _norm(stored), _norm(incoming)
    if new == old:
        return False
    if _MANUFACTURER_JUNK.search(old) and new == _MANUFACTURER_JUNK.sub("", old):
        return True
    if len(stored) not in (CUT_WIDTH, CUT_WIDTH - 1):
        return False
    return len(_MANUFACTURER_JUNK.sub("", new)) > len(old) and new.startswith(old)


_SEARCH_WORD = re.compile(rf"[{_LETTER}]{{2,}}|[0-9]+(?:\.[0-9]+)?")
"""A searchable word of a spelling; letters and digits glued together are two words
("ליים275", "סרדי500ליגורי"), as the basket matcher reads them."""
_PROMO_MARK = re.compile(r"\*+\s*מבצע\s*\*+|(?<![א-ת])מבצע(?![א-ת])")
"""Yohananof's "*מבצע*" ("on sale") prefix: not part of the product's name."""


_WHOLE_LAST_WORD = re.compile(rf"[{_LETTER}]{{3,}}")
"""The last word of a name cut at :data:`CUT_WIDTH` that is kept: letters only, 3+."""


def _spelling_core(name: str | None) -> tuple[str, str] | None:
    """``(core, sure)``: the searchable part of one chain's spelling, and the part of it
    that is certainly whole words.

    Both lose :data:`ELLIPSIS`, stray trailing marks and a promotion mark. A spelling of
    exactly :data:`CUT_WIDTH` characters may be cut inside its last word: ``core`` keeps
    that word only when it is 3+ letters ("סלים דליס שוקולד חלב"; "חר", "50", "1" go),
    and ``sure`` never has it. ``None`` when no letter is left.
    """
    if name is None:
        return None
    text = _PROMO_MARK.sub(" ", name.removesuffix(ELLIPSIS))
    text = text.replace(ALT_NAMES_SEPARATOR.strip(), " ")
    text = _TRAILING_MARKS.sub("", _norm(text)).strip()
    sure = text
    if len(name) == CUT_WIDTH:
        words = text.split()
        if len(words) > 1:
            sure = " ".join(words[:-1])
            if not _WHOLE_LAST_WORD.fullmatch(words[-1]):
                text = sure
    if is_weak_name(text) or is_weak_name(sure):
        return None
    return text, sure


def _relevant(
    core: str,
    known: str,
    manufacturer: str | None,
    sizes: list[_Size],
    unit_type: str | None,
) -> bool:
    """``core`` (another chain's spelling) describes the stored product: it shares a
    word of 3+ letters with the stored name, spellings or manufacturer, or the pack it
    writes agrees with the stored size ("נוטרילון שלב 1 800 גרם" for 800 גרם). Several
    barcodes are two products at two chains ("וורטר 24 גליל" at one, candy at another);
    such a spelling would make an unrelated query find the product."""
    context = known if manufacturer is None else f"{known}{ALT_NAMES_SEPARATOR}{manufacturer}"
    for word in _SEARCH_WORD.findall(core):
        if not word[0].isdigit() and len(word) >= 3 and _has_word(context, word):
            return True
    total = _pack_total(core, unit_type)
    return total is not None and _agrees(total, sizes)


def merge_alt_names(
    alt_names: str | None,
    name: str | None,
    spellings: tuple[str | None, ...],
    *,
    manufacturer: str | None = None,
    sizes: tuple[tuple[Decimal | None, str | None], ...] = (),
) -> str | None:
    """``products.alt_names`` after other spellings of the product were seen.

    ``alt_names`` holds the chains' spellings that the displayed ``name`` does not
    show, separated by :data:`ALT_NAMES_SEPARATOR`, so search and the basket can match
    words only another chain writes (Rami Levy names Nutrilon stage 1 "תרכובת מזון
    לתינוקות", Shufersal "נוטרילון שלב 1 800 גרם"). A spelling is added, as its
    :func:`_spelling_core`, only when it

    * has a searchable word (2+ letters, or a number; never the possibly cut last word
      of a 20-character spelling) that neither ``name`` nor a stored spelling has as a
      whole word,
    * is :func:`_relevant` to the product, and writes no size that contradicts ``sizes``
      (another pack of the line is another product),
    * keeps the column within :data:`ALT_NAMES_MAX` characters.

    The value only grows, and a spelling whose words are all known adds nothing, so
    loading the same files again writes nothing.
    """
    known_sizes = [s for q, u in sizes if (s := _size(q, u))]
    unit_type = next((u for _, u in sizes if u), None)
    current = alt_names
    for spelling in spellings:
        parts = _spelling_core(spelling)
        if parts is None:
            continue
        core, sure = parts
        known = _norm(name or "")
        if current:
            known = f"{known}{ALT_NAMES_SEPARATOR}{current}"
        fresh = [w for w in _SEARCH_WORD.findall(sure) if not _has_word(known, w)]
        if not fresh:
            continue
        if _size_conflict(core, known_sizes):
            continue
        if not _relevant(core, known, manufacturer, known_sizes, unit_type):
            continue
        candidate = core if not current else f"{current}{ALT_NAMES_SEPARATOR}{core}"
        if len(candidate) > ALT_NAMES_MAX:
            continue
        current = candidate
    return current


@dataclass(frozen=True, slots=True)
class ProductRow:
    """The merged columns of one ``products`` row."""

    item_type: int | None
    chain_id: int | None
    name_he: str | None
    manufacturer: str | None
    unit_qty: Decimal | None
    unit_type: str | None
    is_weighted: bool | None
    alt_names: str | None = None


def merge_product(stored: ProductRow | None, incoming: ProductRow) -> ProductRow:
    """The row a product keeps after ``incoming`` (one price record) is loaded.

    Names pass through :func:`clean_cut_name` first. A stored row with no name, no
    manufacturer and no size is a placeholder (a re-keyed code waiting for its first
    file, see ``scraper/tools/rekey_chain_plu.py``) and takes the incoming record
    whole, ``is_weighted`` included. For global barcodes the spellings the name does
    not show are kept in ``alt_names`` (:func:`merge_alt_names`): the incoming one when
    it is not taken as the name, the replaced one when it is.
    """
    incoming_name = clean_cut_name(incoming.name_he, incoming.unit_qty, incoming.unit_type)
    if stored is not None and (
        stored.name_he is None
        and stored.manufacturer is None
        and stored.unit_qty is None
        and stored.unit_type is None
    ):
        fresh = merge_product(None, incoming)
        return ProductRow(
            fresh.item_type if stored.item_type is None else stored.item_type,
            fresh.chain_id if stored.chain_id is None else stored.chain_id,
            fresh.name_he,
            fresh.manufacturer,
            fresh.unit_qty,
            fresh.unit_type,
            fresh.is_weighted,
            stored.alt_names,
        )
    if stored is None:
        qty, unit = merge_size(
            None,
            (incoming.unit_qty, incoming.unit_type),
            name=incoming_name,
            is_weighted=bool(incoming.is_weighted),
        )
        return ProductRow(
            incoming.item_type,
            incoming.chain_id,
            incoming_name,
            incoming.manufacturer,
            qty,
            unit,
            incoming.is_weighted,
            incoming.alt_names,
        )
    item_type = stored.item_type if stored.item_type is not None else incoming.item_type
    is_weighted = stored.is_weighted if stored.is_weighted is not None else incoming.is_weighted
    global_code = item_type == 1

    stored_name = clean_cut_name(stored.name_he, stored.unit_qty, stored.unit_type)
    name = stored_name
    if incoming_name is not None:
        if is_weak_name(stored_name) and not is_weak_name(incoming_name):
            name = incoming_name
        elif stored_name is None:
            name = incoming_name
        elif global_code and better_name(
            stored_name,
            incoming_name,
            sizes=((stored.unit_qty, stored.unit_type), (incoming.unit_qty, incoming.unit_type)),
        ):
            name = incoming_name

    manufacturer = stored.manufacturer
    if stored.manufacturer is None or (
        global_code and better_manufacturer(stored.manufacturer, incoming.manufacturer)
    ):
        manufacturer = incoming.manufacturer if incoming.manufacturer is not None else manufacturer

    qty, unit = merge_size(
        (stored.unit_qty, stored.unit_type),
        (incoming.unit_qty, incoming.unit_type),
        name=name,
        incoming_name=incoming_name if global_code else None,
        # An internal code may be another product at another store of the chain: it
        # only fills an empty size, as before.
        is_weighted=bool(is_weighted) or not global_code,
    )

    alt_names = stored.alt_names
    if global_code and not is_weak_name(name):
        replaced = stored_name if name != stored_name and not is_weak_name(stored_name) else None
        alt_names = merge_alt_names(
            alt_names,
            name,
            (replaced, None if name == incoming_name else incoming_name),
            manufacturer=manufacturer,
            sizes=((qty, unit),),
        )
    return ProductRow(
        item_type,
        stored.chain_id if stored.chain_id is not None else incoming.chain_id,
        name,
        manufacturer,
        qty,
        unit,
        is_weighted,
        alt_names,
    )
