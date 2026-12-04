"""Free-text basket items: which product each store would sell for ``q`` (``POST /v1/basket``).

A family list says "בשר טחון" or "עגבניות", not a barcode. For every ``q`` item and every
store in range this module picks one product (docs/contracts.md section 5):

Matching (name only, whole words)
---------------------------------
``q`` is normalized like search (whitespace collapsed) and split into tokens. A product
matches when every token occurs in ``name_he`` as a whole word: the characters around it
are not letters or digits (``[0-9A-Za-zא-ת]``), so "חלב" never matches "חלבון" and
"פרגיות" never matches "לפרגיות". Hebrew tokens also match their regular singular / plural
/ construct forms and the plene spelling (:func:`word_forms`); a pack word ("שישית") matches
every spelling of it and a "6*330" count (:data:`PACK_WORDS`). Buckets, best first:

0. the name is the phrase,
1. the name starts with the phrase,
2. the name starts with the first token (and has every token),
3. the name contains the phrase,
4. the name contains every token.

"Starts with" looks past a leading pack count ("12 ביצי משק L"). A name with an
:data:`EXCLUDED_WORDS` word that ``q`` lacks never matches (plant-based "בשר טחון ביונד",
"סטייק צ'יפס", "סטייק דג", "פרגית ממולא"). A name with a :data:`DEMOTED_WORDS` word that
``q`` lacks ("במילוי", "בטעם", "ללא", "אומגה", ...) is a variant: it ranks after
every plain match; for red-meat queries poultry is demoted too ("בשר טחון" is beef).

There is no fuzzy arm and no manufacturer arm (unlike ``GET /v1/search``): a substitute
must name the thing that was asked for. Tokens with Latin letters match case-insensitively.
Each token is first checked with plain ``LIKE '%tok%'`` so the ``products_name_trgm`` GIN
index serves the scan; the word-boundary regex rechecks only those rows. Word boundaries
are spelled out as a character class instead of ``\\m``/``\\M``, whose idea of a letter
depends on the database locale.

Choice per store
----------------
* Reference product: among matching products sold in range (ItemType 0 codes only at their
  own chain): the best bucket, plain before variant, widely sold (at >= 4/5 of the stores
  of the most widely sold one), the most common unit dimension, then the cheapest median
  shelf price among those whose price per kg / litre / unit is within
  :data:`UNIT_PRICE_BAND` of the lowest (the plain item in a regular pack: white sugar,
  an 80 g במבה), then store count, name and barcode.
* A store that sells the reference gets it (``match = "exact"``).
* Otherwise the store's own best matching product (``match = "similar"``): plain before
  variant, then bucket (buckets 1 and 2 rank alike; nothing worse than bucket 2 unless the
  reference itself is), then pack size closest to the reference (``|ln(size / reference size)|`` rounded to 0.1, sizes
  in grams / millilitres / units / metres; weighed goods only compare with weighed goods;
  a different or unknown unit ranks last), then lowest effective price for the requested
  quantity. SQL keeps the ``MAX_TIES`` cheapest (by list price) of the best bucket and size
  per store; the caller prices those with promotions and picks the cheapest.
* No matching product at the store: the item is missing there.
* A multi-word ``q`` that matches at no store at all retries once without one word (the
  last first; never down to a size, percent, single letter or pack word only):
  "דוריטוס סגול" -> "דוריטוס". Those lines are always ``similar``. Dropping a pack word
  multiplies the qty and excludes multi-packs: "שישית ספרייט" -> 6 x "ספרייט 1.5 ליטר"
  (the line's ``qty`` is then 6).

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

from app.services.search import MAX_TOKENS, like_escape, normalize_query

MAX_TIES = 5
"""Candidates per (item, store) handed to promotion pricing when bucket and size tie."""
MAX_BLOCKS = 25
"""Items per SQL statement: planning time grows faster than linearly with the number of
CTE blocks (200 items x 8 fallbacks in one statement took over a minute)."""

WORD_CLASS = "0-9A-Za-zא-ת"
_WORD_CHAR = re.compile(f"[{WORD_CLASS}]")
_LATIN = re.compile("[A-Za-z]")
_REGEX_SPECIAL = re.compile(r"([\\.^$|?*+()\[\]{}])")

# Pack size in a common base unit per dimension; weighed goods (price per kg) are their
# own dimension so a 1 kg weighed price never competes with a 500 g pack on size.
_DIM_SQL = """
    CASE
        WHEN p.is_weighted THEN 'w'
        WHEN p.unit_type IN ('גרם', 'קילוגרם') THEN 'm'
        WHEN p.unit_type IN ('מיליליטר', 'ליטר') THEN 'v'
        WHEN p.unit_type = 'יחידות' THEN 'u'
        WHEN p.unit_type = 'מטרים' THEN 'l'
    END
"""
_SIZE_SQL = """
    p.unit_qty * CASE WHEN p.unit_type IN ('קילוגרם', 'ליטר') THEN 1000 ELSE 1 END
"""
UNKNOWN_SIZE_DISTANCE = 99
SIMILAR_MAX_BUCKET = 2
"""A substitute may come from a worse bucket than the reference only down to this one
(the name starts with the first word of ``q`` and has every word): "ביצים 12 יח גדול L"
stands in for "ביצים L", "בשר בקר טחון" for "בשר טחון", but "גומי בננות" never for
"בננה"."""
WIDE_NUM, WIDE_DEN = 4, 5
"""A reference candidate is "widely sold" at >= 4/5 of the store count of the most widely
sold candidate of its bucket."""
UNIT_PRICE_BAND = 1.5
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


def _final(word: str) -> str:
    return word[:-1] + _TO_FINAL.get(word[-1], word[-1])


def _non_final(word: str) -> str:
    return word[:-1] + _FROM_FINAL.get(word[-1], word[-1])


def word_forms(token: str) -> tuple[str, ...]:
    """``token`` plus its regular Hebrew singular/plural forms, token first.

    Chains name fresh goods in the singular ("עגבניה", "בננה") while lists say
    "עגבניות", "בננות"; packs say "מלפפונים" where a list says "מלפפון". Only the regular
    suffixes are folded: ים <-> (none), ות <-> ה / ית, plus the plene spelling יה <-> ייה.
    Each form still has to be a whole word of the product name.
    """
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
    return f"(^|[^{WORD_CLASS}])" if _WORD_CHAR.match(fragment[0]) else ""


def _right(fragment: str) -> str:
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


EXCLUDED_WORDS = (
    # Stand-ins for the real thing: plant-based or imitation products.
    "ביונד",
    "צמחי",
    "צמחית",
    "צמחיים",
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
)
"""A product whose name has one of these words is never a match, unless ``q`` has it."""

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
    "זירו",
    "לייט",
    "אורגני",
    "אורגנית",
    "אורגניים",
    "עצם",
    "תופח",
    "אומגה",
)
"""Variants of the plain item: chosen only when nothing plain matches (unless in ``q``)."""

RED_MEAT_WORDS = frozenset({"בשר", "סטייק", "סטייקים", "אנטריקוט", "טחון"})
POULTRY_WORDS = ("עוף", "הודו", "פרגית", "פרגיות", "חזה", "פטם")
"""Plain "בשר טחון" / "סטייקים" means beef: poultry is demoted unless ``q`` names it."""

PACK_WORDS = {
    "שישיה": 6,
    "שישייה": 6,
    "שישית": 6,
    "שישיית": 6,
}
"""A pack of N of the item ("שישית מירינדה"). All spellings match each other."""

_PACK_MARKERS = r"[0-9]\s*[*xX×]\s*[0-9]|שישי|מארז|רביעי"
"""Names of multi-packs: excluded when a dropped pack word already multiplies the qty."""


def _words_regex(words: Iterable[str]) -> str | None:
    words = list(words)
    if not words:
        return None
    alts = "|".join(regex_escape(w) for w in words)
    return f"(^|[^{WORD_CLASS}])(?:{alts})($|[^{WORD_CLASS}])"


_START = r"^(?:[0-9]+\s+)?"
"""Start of a name, past a leading pack count ("12 ביצי משק L" starts with "ביצים")."""


def _token_regex(token: str, forms: tuple[str, ...]) -> str:
    """Whole-word regex of one token; a pack word also matches "6*330" / "330*6"."""
    word = _left(token) + _alternatives(forms) + _right(token)
    count = PACK_WORDS.get(token)
    if count is None:
        return word
    times = r"\s*[*xX×]\s*"
    return f"(?:{word}|(^|[^0-9]){count}{times}[0-9]|[0-9]{times}{count}($|[^0-9]))"


def token_forms(token: str) -> tuple[str, ...]:
    """Forms a ``q`` token matches: every spelling of a pack word, else :func:`word_forms`."""
    if token in PACK_WORDS:
        return (token, *(w for w in PACK_WORDS if w != token))
    return word_forms(token)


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
    """Names ranked after plain ones: :data:`DEMOTED_WORDS` not in ``q``."""


def query_patterns(q: str, *, single_units: bool = False) -> QueryPatterns | None:
    """Patterns for ``q``; None when nothing is left after normalization.

    ``single_units``: also exclude multi-pack names (the qty is already multiplied).
    """
    q = normalize_query(q)
    if not q:
        return None
    tokens = q.split(" ")[:MAX_TOKENS]
    forms = [token_forms(t) for t in tokens]
    asked = {f.lower() for fs in forms for f in fs}
    phrase = r"\s+".join(_alternatives(f) for f in forms)
    left, right = _left(tokens[0]), _right(tokens[-1])
    exclude = _words_regex(w for w in EXCLUDED_WORDS if w not in asked)
    if single_units:
        exclude = _PACK_MARKERS if exclude is None else f"{exclude}|{_PACK_MARKERS}"
    demoted = [w for w in DEMOTED_WORDS if w not in asked]
    if asked & RED_MEAT_WORDS:
        demoted += [w for w in POULTRY_WORDS if w not in asked]
    return QueryPatterns(
        q=q,
        case_insensitive=_LATIN.search(q) is not None,
        likes=tuple(
            "%" if t in PACK_WORDS else f"%{like_escape(_common_prefix(f))}%"
            for t, f in zip(tokens, forms, strict=True)
        ),
        tokens=tuple(_token_regex(t, f) for t, f in zip(tokens, forms, strict=True)),
        exact=f"^{phrase}[^{WORD_CLASS}]*$",
        prefix=_START + phrase + right,
        head=_START + _alternatives(forms[0]) + _right(tokens[0]),
        phrase=left + phrase + right,
        exclude=exclude,
        demote=_words_regex(demoted),
    )


_CONTENT_TOKEN = re.compile("[א-ת]{2,}|[A-Za-z]{2,}")


def _is_content(token: str) -> bool:
    """A token that names a product (not a size, a percent, a letter or a pack word)."""
    return token not in PACK_WORDS and _CONTENT_TOKEN.search(token) is not None


def reduced_queries(q: str) -> list[tuple[str, int]]:
    """Fallbacks for a ``q`` no store matches: ``q`` minus one token, best first.

    Each is ``(query, qty factor)``. The last token goes first ("דוריטוס סגול" ->
    "דוריטוס"); a variant left without a word naming a product is skipped. Dropping a pack
    word multiplies the qty ("שישית מירינדה" -> 6 x "מירינדה").
    """
    q = normalize_query(q)
    tokens = q.split(" ")[:MAX_TOKENS] if q else []
    out: list[tuple[str, int]] = []
    for k in range(len(tokens) - 1, -1, -1):
        rest = tokens[:k] + tokens[k + 1 :]
        if rest and any(_is_content(t) for t in rest):
            out.append((" ".join(rest), PACK_WORDS.get(tokens[k], 1)))
    return out


@dataclass(frozen=True, slots=True)
class Candidate:
    """A product a store sells for one ``q``."""

    barcode: str
    price: Decimal
    exact: bool
    qty_factor: int = 1
    """Multiplies the requested qty (a dropped pack word: "שישית" -> 6)."""


def _item_sql(i: int, pat: QueryPatterns, params: dict[str, object]) -> tuple[str, str]:
    """CTEs and final SELECT of item ``i``; binds its patterns into ``params``."""
    like = "ILIKE" if pat.case_insensitive else "LIKE"
    rx = "~*" if pat.case_insensitive else "~"
    conds: list[str] = []
    for j, (like_pat, tok_rx) in enumerate(zip(pat.likes, pat.tokens, strict=True)):
        params[f"l{i}_{j}"] = like_pat
        params[f"t{i}_{j}"] = tok_rx
        conds.append(f"p.name_he {like} :l{i}_{j} ESCAPE '\\'")
        conds.append(f"p.name_he {rx} :t{i}_{j}")
    params[f"e{i}"] = pat.exact
    params[f"s{i}"] = pat.prefix
    params[f"h{i}"] = pat.head
    params[f"c{i}"] = pat.phrase
    if pat.exclude is not None:
        params[f"x{i}"] = pat.exclude
        conds.append(f"p.name_he !~* :x{i}")
    demoted = "FALSE"
    if pat.demote is not None:
        params[f"d{i}"] = pat.demote
        demoted = f"(p.name_he ~* :d{i})"
    ctes = f"""
    cand{i} AS MATERIALIZED (
        SELECT p.barcode, p.chain_id, p.name_he,
               CASE WHEN p.name_he {rx} :e{i} THEN 0
                    WHEN p.name_he {rx} :s{i} THEN 1
                    WHEN p.name_he {rx} :h{i} THEN 2
                    WHEN p.name_he {rx} :c{i} THEN 3
                    ELSE 4 END AS bucket,
               {demoted} AS demoted,
               {_DIM_SQL} AS dim,
               {_SIZE_SQL} AS size
        FROM products p
        WHERE {" AND ".join(conds)}
    ),
    offers{i} AS MATERIALIZED (
        SELECT cp.store_id, c.barcode, cp.price, c.bucket, c.demoted, c.dim, c.size,
               c.name_he
        FROM cand{i} c
        JOIN current_prices cp ON cp.barcode = c.barcode
        JOIN stores s ON s.id = cp.store_id
        WHERE cp.store_id = ANY(:ids)
          AND (c.chain_id IS NULL OR c.chain_id = s.chain_id)
    ),
    ref{i} AS MATERIALIZED (
        SELECT barcode, bucket, dim, size
        FROM (
            SELECT w.*,
                   sum(w.n) OVER grp AS dim_n,
                   min(w.unit_price) OVER grp AS min_unit_price
            FROM (
                SELECT g.*,
                       g.n * {WIDE_DEN} >= max(g.n) OVER (PARTITION BY g.bucket, g.demoted)
                                           * {WIDE_NUM} AS wide,
                       CASE WHEN g.dim = 'w' THEN g.med / 1000
                            WHEN g.size > 0 THEN g.med / g.size::float8 END AS unit_price
                FROM (
                    SELECT barcode, bucket, demoted, dim, size, name_he, count(*) AS n,
                           percentile_cont(0.5) WITHIN GROUP (ORDER BY price) AS med
                    FROM offers{i}
                    GROUP BY barcode, bucket, demoted, dim, size, name_he
                ) g
            ) w
            WINDOW grp AS (PARTITION BY w.bucket, w.demoted, w.wide, w.dim)
        ) r
        ORDER BY bucket, demoted, wide DESC, dim_n DESC,
                 (unit_price <= min_unit_price * {UNIT_PRICE_BAND}) DESC NULLS LAST,
                 med, n DESC, name_he NULLS LAST, barcode
        LIMIT 1
    ),
    ranked{i} AS (
        SELECT o.store_id, o.barcode, o.price, o.exact,
               rank() OVER (PARTITION BY o.store_id
                            ORDER BY o.exact DESC, o.demoted, o.tier,
                                     o.size_distance) AS rk,
               row_number() OVER (PARTITION BY o.store_id
                                  ORDER BY o.exact DESC, o.demoted, o.tier,
                                           o.size_distance, o.price, o.barcode) AS rn
        FROM (
            SELECT o.*, (o.barcode = r.barcode) AS exact,
                   -- "starts with the phrase" and "starts with the first word" rank
                   -- alike: "ביצים 18 יח L" vs "30 ביצים L" is a question of size.
                   CASE WHEN o.bucket = 2 THEN 1 ELSE o.bucket END AS tier,
                   CASE WHEN o.dim = r.dim AND o.size > 0 AND r.size > 0
                        THEN round(abs(ln(o.size / r.size)), 1)
                        ELSE {UNKNOWN_SIZE_DISTANCE} END AS size_distance
            FROM offers{i} o CROSS JOIN ref{i} r
            WHERE o.barcode = r.barcode OR o.bucket <= GREATEST(r.bucket, {SIMILAR_MAX_BUCKET})
        ) o
    )"""
    select = (
        f"SELECT {i} AS item, store_id, barcode, price, exact "
        f"FROM ranked{i} WHERE rk = 1 AND rn <= :ties"
    )
    return ctes, select


def match_queries(
    session: Session, queries: Sequence[str], store_ids: Iterable[int]
) -> list[dict[int, list[Candidate]]]:
    """Per query (same order): ``store_id -> candidates`` (one when exact, else ties).

    Stores without any matching product are absent. ``queries`` must already be
    normalized; an empty one yields no candidates. A multi-word query that no store
    matches falls back to the first of its :func:`reduced_queries` that some store
    matches; those candidates are never ``exact``.
    """
    ids = sorted(set(store_ids))
    if not ids:
        return [{} for _ in queries]
    result = _run(session, [query_patterns(q) for q in queries], ids)
    retry: list[tuple[int, int]] = []
    patterns: list[QueryPatterns | None] = []
    for index, q in enumerate(queries):
        if result[index]:
            continue
        for reduced, factor in reduced_queries(q):
            retry.append((index, factor))
            patterns.append(query_patterns(reduced, single_units=factor > 1))
    if not retry:
        return result
    for (index, factor), found in zip(retry, _run(session, patterns, ids), strict=True):
        if result[index] or not found:
            continue
        result[index] = {
            store_id: [
                Candidate(c.barcode, c.price, exact=False, qty_factor=factor)
                for c in candidates
            ]
            for store_id, candidates in found.items()
        }
    return result


def _run(
    session: Session, patterns: Sequence[QueryPatterns | None], ids: list[int]
) -> list[dict[int, list[Candidate]]]:
    """One SQL statement per :data:`MAX_BLOCKS` patterns (None yields no candidates)."""
    result: list[dict[int, list[Candidate]]] = [{} for _ in patterns]
    todo = [(i, pat) for i, pat in enumerate(patterns) if pat is not None]
    for start in range(0, len(todo), MAX_BLOCKS):
        params: dict[str, object] = {"ids": ids, "ties": MAX_TIES}
        ctes: list[str] = []
        selects: list[str] = []
        for i, pat in todo[start : start + MAX_BLOCKS]:
            cte, sel = _item_sql(i, pat, params)
            ctes.append(cte)
            selects.append(sel)
        sql = "WITH" + ",".join(ctes) + "\n" + "\nUNION ALL\n".join(selects)
        for item, store_id, barcode, price, exact in session.execute(text(sql), params):
            result[item].setdefault(int(store_id), []).append(
                Candidate(barcode=barcode, price=price, exact=bool(exact))
            )
    return result


__all__ = [
    "DEMOTED_WORDS",
    "EXCLUDED_WORDS",
    "MAX_TIES",
    "PACK_WORDS",
    "Candidate",
    "QueryPatterns",
    "match_queries",
    "query_patterns",
    "reduced_queries",
    "regex_escape",
    "token_forms",
    "word_forms",
]
