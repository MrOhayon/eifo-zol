"""Extract a product catalog from Israeli supermarket PriceFull files.

Usage::

    python extract.py --in-dir <dir> [--out catalog/out/products.jsonl]

Reads every PriceFull file under ``--in-dir`` (recursively; plain XML, gzip or zip,
detected by magic bytes) as published under the Israeli price-transparency law
(the layout is the same in Shufersal, Rami Levy, Yohananof, Victory, Mahsani
Ashuk and Yeinot Bitan / Carrefour), and writes one JSON line per product:

    {"key", "barcode", "name", "brand", "qty", "unit", "weighted", "truncated",
     "chains", "popularity", "stores", "names"}

``popularity`` = number of chains that sell the product; ``stores`` = number of
store files it appeared in; ``names`` = the top raw name variants.

Rules (checked against the 2026-11-29 samples):

* Only PriceFull files are read. PromoFull / Stores files are ignored (by name, and
  by content: a file without ``Items/Item`` yields nothing).
* For every chain + store only the newest PriceFull file is read, so a raw folder
  that accumulates several days of downloads still counts each store once.
* ``ItemType`` 1 = global barcode: products are merged across chains by
  ``ItemCode``. ``ItemType`` 0 = chain-internal code (Mahsani ``1`` and Victory
  ``1`` are different products), kept as ``int:<ChainID>:<code>`` with no barcode.
* Rows priced at or below 0.05 are vouchers, coupons, fees or test codes, not
  products, and are skipped (same finding as eifo-zol).
* Rami Levy, Carrefour and Yohananof cut ``ItemName`` at 20 characters. The name is
  chosen so that a truncated form loses to its full form: a candidate that is a
  prefix of another candidate is dropped, then the most common name wins, then
  the longest. A truncated name that ``ManufactureItemDescription`` extends is
  replaced by the description.
* Manufacturer placeholders (``לא ידוע``, ``Unknown``, ``משתנה``, ``---``, ``,``,
  empty) become ``null``; legal suffixes (בע"מ ...) are removed, and so is everything
  after them: role prefixes (``היצרן:``, ``מיוצר ע"י``), registration numbers (ח.פ.),
  addresses (רח', ת.ד, a ``דרך ... 1`` street), "(2001" style year tails and anything
  after the first comma. Country-only or code-only values (``מיוצר בגרמניה``,
  ``קוד יצרן JG``, ``שיוך למחסן 17``) become ``null``. At most 40 characters are kept.

Standard library only (Python 3.12).
"""

from __future__ import annotations

import argparse
import gzip
import html
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

CATALOG_DIR = Path(__file__).resolve().parent
DEFAULT_OUT = CATALOG_DIR / "out" / "products.jsonl"

PLACEHOLDER_PRICE = 0.05
TRUNCATION_LENGTH = 20
"""Rami Levy, Carrefour and Yohananof publish at most 20 characters of ItemName."""
TRUNCATING_CHAINS = frozenset({"7290058140886", "7290055700007", "7290803800003"})
"""Chains known to cut names at 20 characters (2026-11-29 samples). Other chains are
detected per file: at least 200 names of 20+ characters, over 90% of them exactly 20."""

CHAIN_NAMES = {
    "7290027600007": "שופרסל",
    "7290058140886": "רמי לוי",
    "7290803800003": "יוחננוף",
    "7290696200003": "ויקטורי",
    "7290661400001": "מחסני השוק",
    "7290055700007": "קרפור / יינות ביתן",
    "7290873255550": "טיב טעם",
    "7290103152017": "אושר עד",
    "7290700100008": "חצי חינם",
    "7290644700005": "יילו",
    "7291056200008": "קופיקס",
}
"""Codes checked against the sample headers and the ``chain_id`` of each scraper class in
il_supermarket_scarper 1.1.3; an unknown chain is reported by its code."""

# --------------------------------------------------------------------------------------
# Reading files
# --------------------------------------------------------------------------------------

_GZIP_MAGIC = b"\x1f\x8b"
_ZIP_MAGIC = b"PK\x03\x04"
_MAX_BYTES = 512 * 1024 * 1024
_XML_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>", re.IGNORECASE)


def read_bytes(path: str | Path) -> bytes:
    """Raw XML bytes of ``path``; gzip / zip are detected by magic bytes (up to 3 rounds)."""
    data = Path(path).read_bytes()
    for _ in range(3):
        if data.startswith(_GZIP_MAGIC):
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = stream.read(_MAX_BYTES + 1)
        elif data.startswith(_ZIP_MAGIC):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                members = [m for m in archive.infolist() if not m.is_dir()]
                if not members:
                    raise ValueError("zip archive contains no files")
                xml_members = [m for m in members if m.filename.lower().endswith(".xml")]
                with archive.open((xml_members or members)[0]) as stream:
                    data = stream.read(_MAX_BYTES + 1)
        else:
            break
        if len(data) > _MAX_BYTES:
            raise ValueError("decompressed content too large")
    return data


def parse_root(data: bytes) -> ET.Element:
    """Parse XML bytes. Falls back to cp1255 / UTF-16 text when expat rejects the bytes."""
    try:
        return ET.fromstring(data)
    except ET.ParseError as first:
        if data.startswith(b"\xef\xbb\xbf"):
            candidates = ("utf-8-sig",)
        elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
            candidates = ("utf-16",)
        elif len(data) > 1 and data[0] != 0 and data[1] == 0:
            candidates = ("utf-16-le",)
        else:
            candidates = ("utf-8", "cp1255")
        for encoding in candidates:
            try:
                text = data.decode(encoding)
            except UnicodeDecodeError:
                continue
            try:
                return ET.fromstring(_XML_DECL_RE.sub("", text, count=1))
            except ET.ParseError:
                continue
        raise first


# --------------------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------------------

_INVISIBLE = dict.fromkeys(map(ord, "‎‏‪‫‬‭‮⁦⁧⁨⁩﻿​"), None)
_WS_RE = re.compile(r"\s+")
_HAS_WORD_RE = re.compile(r"\w")
_HAS_LETTER_RE = re.compile(r"[A-Za-zא-ת]")


def clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    text = _WS_RE.sub(" ", value.translate(_INVISIBLE).replace("\xa0", " ")).strip()
    return text or None


def local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def fields(element: ET.Element) -> dict[str, str | None]:
    """``{lower_tag: cleaned_text}`` of the leaf children (first occurrence wins)."""
    out: dict[str, str | None] = {}
    for child in element:
        if len(child):
            continue
        name = local(child.tag)
        if name and name not in out:
            out[name] = clean_text(child.text)
    return out


def first(record: dict[str, str | None], *names: str) -> str | None:
    for name in names:
        value = record.get(name.lower())
        if value is not None:
            return value
    return None


_PROMO_MARK_RE = re.compile(r"\*?\s*מבצע\s*\*|\*\s*מבצע\s*\*?", re.UNICODE)
_EDGE_JUNK_RE = re.compile(r"^[\s*.,\-_/\\|+#~!:;]+|[\s*.,\-_/\\|+#~!:;{\[(]+$")
_INNER_STARS_RE = re.compile(r"\*+")
_BRACKET_RE = re.compile(r"[{}\[\]]")  # Mahsani supplier tags: "סלמי סרוולד{יחיעם}", "}תנובה"
_GERESH_RE = re.compile(r"[`׳’‘]")  # "גר`", "ג׳" -> "גר'", "ג'"
_GERSHAYIM_RE = re.compile(r"[״“”]")


def clean_name(value: str | None) -> str | None:
    """Product name without HTML entities, promo marks, stray asterisks, supplier
    braces and edge punctuation; geresh / gershayim variants become ' and "."""
    text = clean_text(html.unescape(value) if value else value)
    if text is None:
        return None
    text = _GERESH_RE.sub("'", text)
    text = _GERSHAYIM_RE.sub('"', text)
    text = _PROMO_MARK_RE.sub(" ", text)
    text = _INNER_STARS_RE.sub(" ", text)
    text = _BRACKET_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text).strip()
    text = _EDGE_JUNK_RE.sub("", text).strip()
    if not text or not _HAS_LETTER_RE.search(text):
        return None
    return text


_BRAND_PLACEHOLDERS = frozenset({"לא ידוע", "unknown", "משתנה", "כללי", "general", "null", "none"})
_LEGAL_SUFFIX_RE = re.compile(
    r"[\s,]*(?:בע\"מ|בע'מ|בע״מ|בעמ|בע\"|בע$|אגש\"ח|אגש״ח|ltd\.?|inc\.?|בע\.מ\.?)\s*$",
    re.IGNORECASE,
)


# Manufacturer fields often carry a role prefix, a legal-entity tail or a full address:
# 'יוניליוור ישראל טיפוח אישי וביתי בע"מ, ח.פ. 510516', 'היצרן: קוליוס אס. איי, גריק דיירי',
# 'גלידת שטראוס בע"מ, רחוב החרושת 1, עכו', 'מוצרי עוף טוב (2001'. Only the company name is kept.
_BRAND_ROLE_PREFIX_RE = re.compile(
    r"^(?:היצרן|יצרן|יבואן|היבואן|יבוא ושיווק|יבוא|שיווק|משווק|מיוצר|מיוצר ומשווק|מופץ)"
    r"(?:\s+(?:ע\"י|ע'י|ע״י|עי|על ידי|ב-?))?\s*[:\-]\s*"
    r"|^(?:מיוצר|משווק|מופץ|יוצר|ממולא)\s+(?:ע\"י|ע'י|ע״י|עי|על ידי)\s*:?\s*"
    r"|^ב-\s*"
)
# a legal suffix or registration / address marker: everything from it on is dropped
_BRAND_LEGAL_CUT_RE = re.compile(
    r"\s*(?<!\w)(?:בע\"מ|בע'מ|בע''מ|בע״מ|בע\\\"מ|בע\"\\מ|בעמ\b|בע\.מ\.?|אגש\"ח|אגש״ח|\bltd\b\.?|\binc\b\.?|\bgmbh\b"
    r"|ח\.פ\.?|ח\"פ|ע\.מ\.?|ת\.ד\.?|רח'|רח׳|רחוב|אזה\"ת|אזה״ת|אזור תעשייה|מיקוד"
    r"|יבואן|(?:ו)?משווק\s*(?:ע\"י|עי|על ידי|:)|\bעבור\b)",
    re.IGNORECASE,
)
# "יצרן מכשיר: זובלה", "מיוצר וארוז ע\"י: ר.ס.", "יבואן ומשווק: יוניליוור" → the name after the colon
_BRAND_ROLE_COLON_RE = re.compile(
    r"^ה?(?:יצרן|יבואן|משווק|מיוצר|שיווק|יבוא|ארוז|נארז|מופץ)[^:,]{0,20}:\s*"
)
_BRAND_ROLE_BY_RE = re.compile(
    r"^(?:מיוצר|יוצר|ארוז|נארז|משווק|מופץ|מיובא|יובא|ממולא)(?:\s+ו(?:מיוצר|יוצר|ארוז|נארז|משווק|מופץ|מיובא|יובא|ממולא))*\s+(?:ע\"י|עי|על ידי)\s*:?\s*"
)
_BRAND_UNBALANCED_PAREN_RE = re.compile(r"\s*\([^)]*$")
_BRAND_TRAILING_YEAR_RE = re.compile(r"\s+\(?(?:19|20)\d\d\)?$")
_BRAND_ADDRESS_RE = re.compile(r"^(?:דרך|שדרות|שד'|רח'|רחוב)\s.*\d")
_BRAND_JUNK_RE = re.compile(
    r"^(?:שיוך למחסן|קוד יצרן|קוד ספק|מיוצר ב|יוצר ב|ארץ ייצור|תוצרת|מופק ממקור|מק\"ט|ספק\b)"
)
_BRAND_MAX = 40


def clean_brand(value: str | None) -> str | None:
    text = clean_text(html.unescape(value) if value else value)
    if text is None or text.lower() in _BRAND_PLACEHOLDERS or not _HAS_WORD_RE.search(text):
        return None
    text = _GERSHAYIM_RE.sub('"', _GERESH_RE.sub("'", text))
    text = _BRAND_ROLE_COLON_RE.sub("", text, count=1).strip()
    text = _BRAND_ROLE_BY_RE.sub("", text, count=1).strip()
    text = _BRAND_ROLE_PREFIX_RE.sub("", text, count=1).strip()
    if _BRAND_JUNK_RE.search(text) or _BRAND_ADDRESS_RE.search(text):
        return None
    cut = _BRAND_LEGAL_CUT_RE.search(text)
    if cut and cut.start() > 0:
        text = text[: cut.start()]
    text = text.split(",", 1)[0]
    for _ in range(2):
        text = _LEGAL_SUFFIX_RE.sub("", text)
        text = _BRAND_UNBALANCED_PAREN_RE.sub("", text)
        text = _BRAND_TRAILING_YEAR_RE.sub("", text)
        text = text.strip(" ,.-(:;/")
    text = _WS_RE.sub(" ", text).strip()
    if len(text) > _BRAND_MAX:
        text = text[:_BRAND_MAX].rsplit(" ", 1)[0].strip(" ,.-(:;/")
    if (
        not text
        or text.lower() in _BRAND_PLACEHOLDERS
        or not _HAS_LETTER_RE.search(text)
        or _BRAND_ADDRESS_RE.search(text)
        or _BRAND_JUNK_RE.search(text)
    ):
        return None
    return text


# Non-products that are not priced as placeholders.
_NON_PRODUCT_RE = re.compile(
    r"קופון|שובר|תו סיבוס|תו קני|גיפט ?קארד|כרטיס מתנה|דמי משלוח|דמי ביטול|תוספת למשלוח|פיקדון|פקדון"
    r"|ללא ברקוד|פריט כללי|^(?:קוד )?משלוח|^עמל[הת]\b|^תרומ[הת]\b"
)


_UNIT_WORDS = [
    (re.compile(r"קילוגרם|קילו|ק\"ג|ק״ג|קג\b|kg", re.I), "kg"),
    (re.compile(r"מיליליטר|מיליליטר|מ\"ל|מ״ל|מל\b|ml", re.I), "ml"),
    (re.compile(r"ליטר|ליט|\bל\b|\blt?\b", re.I), "l"),
    (re.compile(r"גרם|גרמים|\bגר\b|\bג\b|\bg\b|gr", re.I), "g"),
    (re.compile(r"יחידה|יחידות|יח'|יח\b|unit|מארז|זוג", re.I), "unit"),
]


def parse_unit(*texts: str | None) -> str | None:
    """First recognizable unit among ``texts`` (UnitQty, then UnitOfMeasure)."""
    for text in texts:
        if not text or text == "לא ידוע":
            continue
        stripped = re.sub(r"[\d.,]+", " ", text)
        for pattern, unit in _UNIT_WORDS:
            if pattern.search(stripped):
                return unit
    return None


def parse_number(value: str | None) -> float | None:
    if not value:
        return None
    match = re.search(r"\d+(?:\.\d+)?", value.replace(",", "."))
    if not match:
        return None
    number = float(match.group())
    return number if number > 0 else None


def to_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "כן"}


def normalized_name_key(name: str) -> str:
    return re.sub(r"[^\w]+", "", name).lower()


# --------------------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------------------

_PRICE_FULL_RE = re.compile(r"pricefull", re.IGNORECASE)
_NAME_RE = re.compile(
    r"pricefull(?P<chain>\d{13})-(?:(?P<sub>\d+)-)?(?P<store>\d+)-(?P<ts>\d{8}(?:-?\d{4,6})?)",
    re.IGNORECASE,
)


def is_price_full(path: Path) -> bool:
    name = path.name
    return bool(_PRICE_FULL_RE.search(name)) and not name.lower().startswith(("promo", "stores"))


@dataclass(frozen=True)
class PriceFile:
    path: Path
    store_key: tuple[str, str]  # (chain from file name or folder, sub-store id)
    ts: str


def discover(in_dir: Path) -> list[PriceFile]:
    """PriceFull files under ``in_dir``, newest one per (chain, sub-chain, store)."""
    newest: dict[tuple[str, str], PriceFile] = {}
    for path in sorted(p for p in in_dir.rglob("*") if p.is_file() and is_price_full(p)):
        match = _NAME_RE.search(path.name)
        if match:
            key = (match["chain"], f"{match['sub'] or ''}-{match['store']}")
            ts = re.sub(r"\D", "", match["ts"]).ljust(14, "0")
        else:
            key = (str(path.parent), path.name)
            ts = f"{int(path.stat().st_mtime):014d}"
        current = newest.get(key)
        if current is None or ts > current.ts or (ts == current.ts and str(path) > str(current.path)):
            newest[key] = PriceFile(path, key, ts)
    return sorted(newest.values(), key=lambda f: str(f.path))


# --------------------------------------------------------------------------------------
# Aggregation
# --------------------------------------------------------------------------------------


@dataclass
class Product:
    key: str
    barcode: str | None
    names: Counter = field(default_factory=Counter)  # cleaned name -> #files
    cut: dict = field(default_factory=dict)  # cleaned name -> True if every source may be cut at 20
    descriptions: Counter = field(default_factory=Counter)
    brands: Counter = field(default_factory=Counter)
    units: Counter = field(default_factory=Counter)  # (qty, unit, weighted)
    chains: set = field(default_factory=set)
    stores: set = field(default_factory=set)


@dataclass
class ChainStats:
    files: int = 0
    items: int = 0
    global_items: int = 0
    internal_items: int = 0
    skipped: Counter = field(default_factory=Counter)
    products: set = field(default_factory=set)


class Extractor:
    def __init__(self) -> None:
        self.products: dict[str, Product] = {}
        self.chains: dict[str, ChainStats] = defaultdict(ChainStats)
        self.errors: list[str] = []

    # one file ---------------------------------------------------------------------
    def add_file(self, path: Path) -> None:
        try:
            root = parse_root(read_bytes(path))
        except (OSError, ValueError, ET.ParseError, zipfile.BadZipFile, EOFError) as exc:
            self.errors.append(f"{path.name}: {exc}")
            return
        header = fields(root)
        chain = first(header, "ChainID", "ChainId")
        if not chain or not chain.strip("0"):  # missing or the all-zero placeholder
            match = _NAME_RE.search(path.name)
            chain = match["chain"] if match else path.parent.name
        store = f"{chain}:{first(header, 'SubChainID', 'SubChainId') or ''}:{(first(header, 'StoreID', 'StoreId') or path.name).lstrip('0')}"
        items = [fields(e) for e in root.iter() if local(e.tag) == "item"]
        if not items:
            self.errors.append(f"{path.name}: no <Item> rows (not a price file?)")
            return
        truncates = chain in TRUNCATING_CHAINS or file_truncates(items)
        stats = self.chains[chain]
        stats.files += 1
        for item in items:
            stats.items += 1
            self._add_item(item, chain, store, stats, truncates)

    def _add_item(
        self, f: dict[str, str | None], chain: str, store: str, stats: ChainStats, truncates: bool
    ) -> None:
        code = (first(f, "ItemCode") or "").replace(" ", "")
        if not code or not code.isdigit():
            stats.skipped["bad ItemCode"] += 1
            return
        item_type = (first(f, "ItemType") or "1").strip()
        price = parse_number(first(f, "ItemPrice"))
        if price is None or price <= PLACEHOLDER_PRICE:
            stats.skipped["placeholder price"] += 1
            return
        raw_name = clean_text(first(f, "ItemName"))
        name = clean_name(raw_name)
        if name is None:
            stats.skipped["no name"] += 1
            return
        if _NON_PRODUCT_RE.search(name):
            stats.skipped["non-product"] += 1
            return
        if item_type == "0":
            key, barcode = f"int:{chain}:{code}", None
            stats.internal_items += 1
        elif item_type == "1":
            barcode = code.lstrip("0") or code
            key = barcode
            stats.global_items += 1
        else:
            stats.skipped["bad ItemType"] += 1
            return

        product = self.products.get(key)
        if product is None:
            product = self.products[key] = Product(key=key, barcode=barcode)
        product.names[name] += 1
        cut = truncates and len(raw_name or "") == TRUNCATION_LENGTH
        product.cut[name] = product.cut.get(name, True) and cut
        desc = clean_name(first(f, "ManufactureItemDescription", "ManufacturerItemDescription"))
        if desc and desc != name:
            product.descriptions[desc] += 1
        brand = clean_brand(first(f, "ManufactureName", "ManufacturerName"))
        if brand:
            product.brands[brand] += 1
        weighted = to_bool(first(f, "bIsWeighted"))
        unit = parse_unit(first(f, "UnitQty"), first(f, "UnitOfMeasure"))
        qty = parse_number(first(f, "Quantity"))
        if unit or qty:
            product.units[(qty, unit, weighted)] += 1
        product.chains.add(chain)
        product.stores.add(store)
        stats.products.add(key)

    # output -----------------------------------------------------------------------
    def records(self) -> Iterator[dict]:
        for product in self.products.values():
            name = choose_name(product.names)
            name, truncated = finish_name(name, product.cut.get(name, False), product.descriptions)
            brand = product.brands.most_common(1)[0][0] if product.brands else None
            qty = unit = None
            weighted = False
            if product.units:
                (qty, unit, weighted), _ = max(
                    product.units.items(), key=lambda kv: (kv[1], kv[0][1] is not None, kv[0][0] or 0)
                )
            if qty is not None and qty == int(qty):
                qty = int(qty)
            chains = sorted(product.chains)
            yield {
                "key": product.key,
                "barcode": product.barcode,
                "name": name,
                "brand": brand,
                "qty": qty,
                "unit": unit,
                "weighted": weighted,
                "truncated": truncated,
                "chains": chains,
                "popularity": len(chains),
                "stores": len(product.stores),
                "names": [n for n, _ in product.names.most_common(3)],
            }


def choose_name(names: Counter) -> str:
    """Most common untruncated name (see module docstring)."""
    candidates = list(names)
    folded = {n: n.replace("'", "").replace('"', "") for n in candidates}
    keep = [
        n for n in candidates
        if not any(o != n and len(folded[o]) > len(folded[n]) and folded[o].startswith(folded[n]) for o in candidates)
    ]
    # A dropped prefix still votes for the name that extends it.
    votes = Counter()
    for n in keep:
        votes[n] = sum(c for o, c in names.items() if folded[n].startswith(folded[o]))
    best = max(keep, key=lambda n: (votes[n], len(n), n))
    return best


def file_truncates(items: list[dict[str, str | None]]) -> bool:
    """True when a file evidently cuts ItemName at 20 characters (see TRUNCATING_CHAINS)."""
    lengths = [len(clean_text(first(f, "ItemName")) or "") for f in items]
    long_names = sum(1 for n in lengths if n >= TRUNCATION_LENGTH)
    exact = sum(1 for n in lengths if n == TRUNCATION_LENGTH)
    return long_names >= 200 and exact / long_names > 0.9


def finish_name(name: str, cut: bool, descriptions: Counter | None = None) -> tuple[str, bool]:
    """Repair a name cut at 20 characters (``cut``): use a description that extends it,
    else drop a dangling one-letter last word ("אוראו וניל 176 גרם ב").
    A 20-character name that a description extends is extended even when no source is
    known to cut (Mahsani's short ItemName "100% מיץ תפוזים סחוט" + description
    "100% מיץ תפוזים סחוט ולנסיה"), so sibling products do not end up with one name.
    Returns (name, truncated)."""
    if descriptions and (cut or len(name) == TRUNCATION_LENGTH):
        longer = [d for d in descriptions if len(d) > len(name) and d.startswith(name)]
        if longer:
            return max(longer, key=lambda d: (descriptions[d], -len(d))), False
    if not cut:
        return name, False
    words = name.split(" ")
    if len(words) > 1 and len(words[-1]) == 1 and not words[-1].isdigit():
        name = _EDGE_JUNK_RE.sub("", " ".join(words[:-1])).strip() or name
    return name, True


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------


def run(in_dir: Path, out: Path, *, quiet: bool = False) -> dict:
    files = discover(in_dir)
    extractor = Extractor()
    for price_file in files:
        extractor.add_file(price_file.path)
    records = sorted(extractor.records(), key=lambda r: (-r["popularity"], -r["stores"], r["name"], r["key"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(out)

    report = {
        "files": len(files),
        "products": len(records),
        "global": sum(1 for r in records if r["barcode"]),
        "internal": sum(1 for r in records if not r["barcode"]),
        "by_popularity": dict(sorted(Counter(r["popularity"] for r in records).items())),
        "chains": {
            chain: {
                "name": CHAIN_NAMES.get(chain, chain),
                "files": s.files,
                "items": s.items,
                "global": s.global_items,
                "internal": s.internal_items,
                "skipped": dict(s.skipped),
                "products": len(s.products),
            }
            for chain, s in sorted(extractor.chains.items())
        },
        "errors": extractor.errors,
    }
    if not quiet:
        print_report(report, out)
    return report


def print_report(report: dict, out: Path) -> None:
    print(f"files read: {report['files']}")
    print(f"{'chain':<22}{'files':>6}{'items':>8}{'global':>8}{'internal':>9}{'skipped':>8}{'products':>9}")
    for chain, s in report["chains"].items():
        print(
            f"{s['name'][:20]:<22}{s['files']:>6}{s['items']:>8}{s['global']:>8}{s['internal']:>9}"
            f"{sum(s['skipped'].values()):>8}{s['products']:>9}"
        )
    print(f"products: {report['products']} (global barcodes {report['global']}, chain-internal {report['internal']})")
    print("products by #chains:", ", ".join(f"{k}: {v}" for k, v in report["by_popularity"].items()))
    for error in report["errors"]:
        print("error:", error)
    print(f"wrote {out}")


def main(argv: Iterable[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    parser = argparse.ArgumentParser(description="Extract products from PriceFull files into products.jsonl")
    parser.add_argument("--in-dir", required=True, type=Path, help="folder with PriceFull files (searched recursively)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"output JSONL (default {DEFAULT_OUT})")
    parser.add_argument("--json-report", type=Path, help="also write the per-chain report as JSON")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not args.in_dir.is_dir():
        print(f"error: {args.in_dir} is not a folder", file=sys.stderr)
        return 2
    report = run(args.in_dir, args.out)
    if args.json_report:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["files"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
