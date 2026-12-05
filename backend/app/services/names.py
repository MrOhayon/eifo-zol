"""Display-only cleanup of chain product names and manufacturers.

Chains publish names cut at a fixed width (Rami Levy and Yayno/Carrefour at 20
characters: "חלב טרי 3% 1 ליטר רמ") and with stray marks ("ביצים L 12 יח*",
"פסטת ביצים 250 גרם -"). :func:`display_name` tidies a name for API responses only:
search and the basket keep matching on ``products.name_he`` as stored.

Rules:

* trailing ``*`` / backtick and a trailing " -", " ." or " ," are removed;
* only for a name of exactly :data:`CUT_WIDTH` characters with at least 3 words, where
  the word before the last does not end in a digit (so "100 ג", "2 ל", "250 מ" and
  "700 ס\"ל" stay): a last word of 1-2 Hebrew letters that is not a unit, of 1-3 Hebrew
  letters ending in a quote mark ("בע\""), or a bare number that is a strict digit
  prefix of the pack size ("50" of 500 g) is a cut fragment and becomes "…".

Latin sizes (L, M, XL) and producer names such as "מ.לסר" are never touched.
"""

from __future__ import annotations

import re
from decimal import Decimal

from app.services.basket_match import pack_count, token_forms

CUT_WIDTH = 20
"""The width at which some chains cut names."""
ELLIPSIS = "…"
_UNIT_FRAGMENTS = frozenset({"ג", "גר", "ל", "מל", "מ", "יח", "קג", 'ק"ג', 'ס"מ', "סמ"})
_TRAILING_MARKS = re.compile(r"(?:[*`]+|\s+[-.,]|(?<=[^\s0-9])[.,])+$")
"""Stray marks at the end: "*", a spaced " -", a period glued to a word ("קפוא.")."""
_CUT_DECIMAL = re.compile("[0-9]+[.,]")
"""A size cut after its decimal point ("מחטא בגדים 1." of 1.5 L)."""
_TIMES = ("*", "x", "X", "×")
_SHORT_HEBREW = re.compile("[א-ת]{1,2}")
_QUOTED_HEBREW = re.compile("[א-ת]{1,3}[\"'׳״]")
_DIGITS = re.compile("[0-9]+")
_QUOTE_MARKS = "\"'׳״"
_MANUFACTURER_TAIL = re.compile(rf"\s+בע[{_QUOTE_MARKS}]*מ?[{_QUOTE_MARKS}]*\s*$")
"""A trailing "בע"מ" in any spelling, also cut ("בע"", "בע")."""
_ESCAPED_QUOTE = re.compile(rf"\\+(?=[{_QUOTE_MARKS}])|(?<=[{_QUOTE_MARKS}])\\+")
"""A backslash some chains store next to a quote mark (בע\\"מ, בע"\\מ, ד\\"ר)."""


_MANUFACTURER_MARKS = re.compile(r"(?:\s*[,\-])+$")
"""A trailing comma or dash left by the chain ("קאלוו קונסרבס ס.ל.יו. ,")."""


def _size_digits(unit_qty: Decimal | None) -> str | None:
    if unit_qty is None or unit_qty <= 0:
        return None
    text = format(unit_qty.normalize(), "f")
    return text.replace(".", "")


def display_name(name: str | None, unit_qty: Decimal | None = None) -> str | None:
    """``name`` without a cut last fragment or stray trailing marks (see module doc)."""
    if name is None:
        return None
    raw = _ESCAPED_QUOTE.sub("", name).strip()
    cut = len(name) == CUT_WIDTH
    if cut:
        words = raw.split()
        if len(words) >= 3 and _CUT_DECIMAL.fullmatch(words[-1]):
            return " ".join(words[:-1]) + ELLIPSIS
    text = _TRAILING_MARKS.sub("", raw).rstrip()
    if not text:
        return name
    if cut:
        words = text.split()
        # "דוריטוס גריל 10 * 25": a pack multiplier, not a cut size.
        after_times = len(words) >= 2 and words[-2].endswith(_TIMES)
        if len(words) >= 3 and not words[-2][-1:].isdigit() and not after_times:
            last = words[-1]
            fragment = (
                _SHORT_HEBREW.fullmatch(last) and last not in _UNIT_FRAGMENTS
            ) or _QUOTED_HEBREW.fullmatch(last)
            if not fragment and _DIGITS.fullmatch(last):
                size = _size_digits(unit_qty)
                fragment = bool(size) and size != last and size.startswith(last)
            if fragment:
                text = " ".join(words[:-1]) + ELLIPSIS
    return text


def display_size(
    name: str | None, unit_qty: Decimal | None, unit_type: str | None
) -> tuple[Decimal | None, str | None]:
    """``(unit_qty, unit_type)`` to show: a unit count of 0 or 1 for a pack whose name
    says "12 יח" is that count; a size of 0 or less is no size."""
    if unit_type == "יחידות" and (unit_qty is None or unit_qty <= 1):
        # "12 ביצים" packs often say 1 (or 0) units: the count in the name is the size.
        count = pack_count(name, None, None)
        if count > 1:
            unit_qty = Decimal(count)
    if unit_qty is not None and unit_qty <= 0:
        return None, None
    return unit_qty, unit_type


_NAME_WORD = re.compile("[0-9A-Za-zא-ת%]+")
_ALT_SEP = " | "


def _asked_words(name: str, tokens: list[str]) -> int:
    """How many of ``tokens`` (each with its Hebrew forms) are words of ``name``."""
    words = {w.lower() for w in _NAME_WORD.findall(name)}
    return sum(
        1
        for token in tokens
        if words & {f.lower() for f in token_forms(token)} or token.lower() in words
    )


def fuller_name(name: str | None, alt_names: str | None, q: str | None) -> str | None:
    """Another chain's spelling to show instead of a name cut at :data:`CUT_WIDTH`
    ("תרכובת מזון לתינוקות", "מרבה סלים דליס שוקול") when it names more words of ``q``
    ("נוטרילון שלב 1 800 גרם"); ``name`` otherwise. Ties go to a spelling that is not
    cut itself, then to the longer one."""
    if not name or not alt_names or not q or len(name) != CUT_WIDTH:
        return name
    tokens = [t for t in _NAME_WORD.findall(q) if t]
    if not tokens:
        return name
    own = _asked_words(name, tokens)
    best: tuple[int, bool, int] | None = None
    chosen = name
    for spelling in alt_names.split(_ALT_SEP):
        spelling = spelling.strip()
        if not spelling or spelling == name:
            continue
        key = (
            _asked_words(spelling, tokens),
            len(spelling) != CUT_WIDTH,
            len(spelling),
        )
        if key[0] > own and (best is None or key > best):
            best, chosen = key, spelling
    return chosen


def display_manufacturer(value: str | None) -> str | None:
    """A manufacturer without a trailing (possibly cut) "בע\"מ"."""
    if value is None:
        return None
    raw = _ESCAPED_QUOTE.sub("", value).strip()
    text = _MANUFACTURER_TAIL.sub("", raw)
    text = _MANUFACTURER_MARKS.sub("", text).rstrip()
    if len(value) == CUT_WIDTH:
        # "פרימיום-חברה לדברי מ": a name cut inside its last word.
        words = text.split()
        if len(words) >= 2 and _SHORT_HEBREW.fullmatch(words[-1]):
            text = " ".join(words[:-1]) + ELLIPSIS
    return text or value


__all__ = ["display_manufacturer", "display_name", "display_size", "fuller_name"]
