"""Build trimmed, structurally intact test fixtures from the full sample files.

Reads ``data/samples/<ScraperClassName>/`` and writes
``scraper/tests/fixtures/<ScraperClassName>/`` with the same file names:

* **Stores** files are copied byte for byte (they are small and every store matters).
* **PriceFull / Price** files keep the header and the first ``--items`` items plus
  the first item of every distinct (UnitQty, UnitOfMeasure, bIsWeighted, ItemType)
  combination and AllowDiscount value, plus a few items of every kept promotion.
* **PromoFull / Promo** files keep the header and a set of promotions that covers
  every distinct ClubID form, RewardType, DiscountType, IsGiftItem value, ItemType,
  promo-level field, multi-group / multi-item / MinQty > 1 / items-that-differ
  promotion, preferring promotions whose items are in the PriceFull file and that
  have few items; then up to ``--promos`` more whose items are in the trimmed prices.

The output keeps the original encoding, BOM, XML declaration (only if present)
and line endings. Run from the repo root::

    .venv/Scripts/python.exe scraper/tools/trim_fixture.py
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lxml import etree  # noqa: E402

from scraper.parsers.common import (  # noqa: E402
    FileKind,
    child,
    children,
    detect_file_kind,
    find_path,
    iter_named,
    load_xml,
    path_text,
    read_header,
    read_xml_bytes,
    record_fields,
    to_decimal,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SAMPLES = REPO_ROOT / "data" / "samples"
DEFAULT_OUT = REPO_ROOT / "scraper" / "tests" / "fixtures"
MAX_ITEMS_PER_COVERAGE_PROMO = 30
PRICE_ITEMS_PER_PROMO = 3

_BOMS = (
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)
_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>")
_DECL_ENCODING_RE = re.compile(r"""encoding\s*=\s*["']([A-Za-z0-9._-]+)["']""")


# --------------------------------------------------------------------------------------
# Encoding-preserving read / write
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceFormat:
    """How the original file was encoded, so the trimmed copy can match it."""

    bom: bytes
    encoding: str
    declaration: str | None
    crlf: bool


def sniff_format(raw: bytes) -> SourceFormat:
    """Detect BOM, text encoding, verbatim XML declaration and CRLF line endings."""
    bom, encoding = b"", None
    for candidate, name in _BOMS:
        if raw.startswith(candidate):
            bom, encoding = candidate, name
            break
    body = raw[len(bom) :]
    if encoding is None:
        head = body[:200].decode("ascii", errors="ignore")
        decl_enc = _DECL_ENCODING_RE.search(head) if head.lstrip().startswith("<?xml") else None
        encoding = decl_enc.group(1).lower() if decl_enc else "utf-8"
    text = body.decode(encoding)
    decl = _DECL_RE.match(text)
    return SourceFormat(
        bom=bom,
        encoding=encoding,
        declaration=decl.group(0) if decl else None,
        crlf="\r\n" in text[:20000],
    )


def serialize_like(root: etree._Element, fmt: SourceFormat) -> bytes:
    """Serialise ``root`` with the original declaration, line endings, encoding and BOM."""
    text = etree.tostring(root, encoding="unicode")
    if fmt.crlf:
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    if fmt.declaration:
        text = fmt.declaration + text
    return fmt.bom + text.encode(fmt.encoding)


def keep_children(container: etree._Element, keep: Iterable[etree._Element]) -> None:
    """Remove every element child of ``container`` not in ``keep``; fix the last tail."""
    keep_ids = {id(e) for e in keep}
    kids = children(container)
    if not kids:
        return
    closing_tail = kids[-1].tail
    for kid in kids:
        if id(kid) not in keep_ids:
            container.remove(kid)
    remaining = children(container)
    if remaining:
        remaining[-1].tail = closing_tail


# --------------------------------------------------------------------------------------
# Selection
# --------------------------------------------------------------------------------------


def item_code(element: etree._Element) -> str | None:
    return record_fields(element).get("itemcode")


def price_items(root: etree._Element) -> tuple[etree._Element, list[etree._Element]]:
    container = child(root, "Items", "Products")
    if container is None:
        raise ValueError("price file has no <Items> container")
    return container, children(container, "Item", "Product")


def promo_items(promo: etree._Element) -> list[etree._Element]:
    """Promotion item elements in both layouts (Groups/.../PromotionItem or PromotionItems/Item)."""
    standard = list(iter_named(promo, "PromotionItem"))
    if standard:
        return standard
    container = find_path(promo, "PromotionItems")
    return children(container, "Item") if container is not None else []


@dataclass
class PromoInfo:
    index: int
    element: etree._Element
    codes: list[str]
    features: set[tuple[str, ...]] = field(default_factory=set)


def _decimal_or_none(value: str | None) -> Decimal | None:
    try:
        return to_decimal(value)
    except (ValueError, TypeError):
        return None


def describe_promo(index: int, promo: etree._Element) -> PromoInfo:
    """Collect the variant features a fixture should cover for one promotion."""
    items = promo_items(promo)
    item_fields = [record_fields(i) for i in items]
    codes = [c for c in (f.get("itemcode") for f in item_fields) if c]
    promo_fields = record_fields(promo)
    info = PromoInfo(index=index, element=promo, codes=codes)
    feats = info.features

    club = promo_fields.get("clubid") or path_text(promo, "Clubs/ClubId")
    feats.add(("club", club or ""))
    for name in ("discounttype", "isgiftitem", "rewardtype"):
        values = {promo_fields.get(name)} | {f.get(name) for f in item_fields if name in f}
        for value in values:
            if value is not None or name in promo_fields:
                feats.add((name, value or ""))
    for f in item_fields:
        feats.add(("itemtype", f.get("itemtype") or ""))
    for name, value in promo_fields.items():
        if value is not None:
            feats.add(("field", name))
    for path in ("Remarks/Remark", "AdditionalRestrictions/AdditionalIsCoupon"):
        if find_path(promo, path) is not None:
            feats.add(("path", path))
    if len(list(iter_named(promo, "Group"))) > 1:
        feats.add(("multi-group",))
    if len(codes) >= 2:
        feats.add(("multi-item",))
    min_qtys = [_decimal_or_none(promo_fields.get("minqty"))] + [
        _decimal_or_none(f.get("minqty")) for f in item_fields
    ]
    if any(q is not None and q > 1 for q in min_qtys):
        feats.add(("minqty>1",))
    prices = [promo_fields.get("discountedprice")] + [f.get("discountedprice") for f in item_fields]
    if not any(prices):
        feats.add(("no-discountedprice",))
    for name in ("discountedprice", "minqty", "rewardtype"):
        if len({f.get(name) for f in item_fields}) > 1:
            feats.add(("items-differ", name))
    return info


def select_promos(
    promos: list[PromoInfo],
    full_price_codes: set[str],
    trimmed_price_codes: set[str],
    extra: int,
) -> list[PromoInfo]:
    """Cover every feature once, then add ``extra`` promos overlapping the trimmed prices."""

    def rank(p: PromoInfo) -> tuple[int, int, int, int]:
        overlap = sum(1 for c in p.codes if c in full_price_codes)
        too_big = int(len(p.codes) > MAX_ITEMS_PER_COVERAGE_PROMO)
        return (too_big, -min(overlap, 1), len(p.codes), p.index)

    chosen: dict[int, PromoInfo] = {}
    all_features = sorted({f for p in promos for f in p.features})
    for feature in all_features:
        if any(feature in p.features for p in chosen.values()):
            continue
        candidates = [p for p in promos if feature in p.features]
        best = min(candidates, key=rank)
        chosen[best.index] = best

    added = 0
    for p in promos:
        if added >= extra:
            break
        if p.index in chosen or len(p.codes) > MAX_ITEMS_PER_COVERAGE_PROMO:
            continue
        if any(c in trimmed_price_codes for c in p.codes):
            chosen[p.index] = p
            added += 1
    return sorted(chosen.values(), key=lambda p: p.index)


def select_price_items(items: list[etree._Element], first_n: int) -> list[int]:
    """Indices of the first ``first_n`` items plus one item per variant combination."""
    keep: set[int] = set(range(min(first_n, len(items))))
    seen: set[tuple[str, ...]] = set()
    for idx, item in enumerate(items):
        f = record_fields(item)
        keys = (
            (
                "units",
                f.get("unitqty") or "",
                f.get("unitofmeasure") or "",
                f.get("bisweighted") or "",
                f.get("itemtype") or "",
            ),
            ("allowdiscount", f.get("allowdiscount") or ""),
            ("empty-quantity", str(not f.get("quantity"))),
        )
        for key in keys:
            if key not in seen:
                seen.add(key)
                keep.add(idx)
    return sorted(keep)


# --------------------------------------------------------------------------------------
# Per-chain driver
# --------------------------------------------------------------------------------------


@dataclass
class ChainFiles:
    stores: list[Path] = field(default_factory=list)
    prices: list[Path] = field(default_factory=list)
    promos: list[Path] = field(default_factory=list)


def classify(directory: Path) -> ChainFiles:
    files = ChainFiles()
    for path in sorted(directory.iterdir()):
        if not path.is_file():
            continue
        kind = detect_file_kind(path.name)
        if kind is FileKind.STORES:
            files.stores.append(path)
        elif kind in (FileKind.PRICE_FULL, FileKind.PRICE):
            files.prices.append(path)
        elif kind in (FileKind.PROMO_FULL, FileKind.PROMO):
            files.promos.append(path)
    return files


def _output_name(path: Path) -> str:
    name = path.name
    return name[:-3] if name.lower().endswith(".gz") else name


def trim_chain(source_dir: Path, out_dir: Path, first_n: int, extra_promos: int) -> list[str]:
    """Trim one chain directory; returns human-readable summary lines."""
    files = classify(source_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: set[str] = set()
    report: list[str] = []

    for path in files.stores:
        target = out_dir / _output_name(path)
        if path.name.lower().endswith(".gz"):
            target.write_bytes(read_xml_bytes(path))
        else:
            shutil.copyfile(path, target)
        written.add(target.name)
        report.append(f"  {target.name}: copied ({target.stat().st_size} bytes)")

    # Parse every price file once; promos pair with the price file of the same store
    # when there is one, else with the first price file.
    price_docs = []
    for path in files.prices:
        raw = read_xml_bytes(path)
        root = load_xml(raw)
        container, items = price_items(root)
        price_docs.append((path, raw, root, container, items, read_header(root).store_code))

    extra_codes_by_price: dict[int, list[str]] = {i: [] for i in range(len(price_docs))}
    initial_keep = {i: select_price_items(doc[4], first_n) for i, doc in enumerate(price_docs)}

    for path in files.promos:
        raw = read_xml_bytes(path)
        root = load_xml(raw)
        store = read_header(root).store_code
        price_idx = next(
            (i for i, d in enumerate(price_docs) if d[5] == store), 0 if price_docs else None
        )
        full_codes: set[str] = set()
        trimmed_codes: set[str] = set()
        if price_idx is not None:
            items = price_docs[price_idx][4]
            full_codes = {c for c in (item_code(i) for i in items) if c}
            trimmed_codes = {c for c in (item_code(items[k]) for k in initial_keep[price_idx]) if c}
        container = child(root, "Promotions")
        if container is None:
            raise ValueError(f"{path.name}: no <Promotions> container")
        promos = [describe_promo(i, p) for i, p in enumerate(children(container, "Promotion"))]
        chosen = select_promos(promos, full_codes, trimmed_codes, extra_promos)
        if price_idx is not None:
            for promo in chosen:
                in_prices = [c for c in promo.codes if c in full_codes]
                extra_codes_by_price[price_idx].extend(in_prices[:PRICE_ITEMS_PER_PROMO])
        keep_children(container, [p.element for p in chosen])
        target = out_dir / _output_name(path)
        target.write_bytes(serialize_like(root, sniff_format(raw)))
        written.add(target.name)
        clubs = sorted({f[1] for p in chosen for f in p.features if f[0] == "club"})
        report.append(
            f"  {target.name}: {len(chosen)}/{len(promos)} promotions, "
            f"{sum(len(p.codes) for p in chosen)} item refs, clubs={clubs}"
        )

    for i, (path, raw, root, container, items, _store) in enumerate(price_docs):
        keep = set(initial_keep[i])
        wanted = set(extra_codes_by_price[i])
        for idx, item in enumerate(items):
            if item_code(item) in wanted:
                keep.add(idx)
        keep_children(container, [items[k] for k in sorted(keep)])
        target = out_dir / _output_name(path)
        target.write_bytes(serialize_like(root, sniff_format(raw)))
        written.add(target.name)
        report.append(f"  {target.name}: {len(keep)}/{len(items)} items")

    for stale in out_dir.iterdir():
        if stale.is_file() and stale.name not in written and detect_file_kind(stale.name):
            stale.unlink()
            report.append(f"  removed stale {stale.name}")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--samples", type=Path, default=DEFAULT_SAMPLES)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--items", type=int, default=40, help="first N price items to keep")
    parser.add_argument(
        "--promos", type=int, default=15, help="extra promos overlapping the trimmed prices"
    )
    parser.add_argument("chains", nargs="*", help="ScraperClassName folders (default: all)")
    args = parser.parse_args(argv)

    chain_dirs = sorted(d for d in args.samples.iterdir() if d.is_dir())
    if args.chains:
        chain_dirs = [d for d in chain_dirs if d.name in set(args.chains)]
    for chain_dir in chain_dirs:
        if not any(p.is_file() for p in chain_dir.iterdir()):
            print(f"{chain_dir.name}: no sample files, skipped")
            continue
        print(chain_dir.name)
        for line in trim_chain(chain_dir, args.out / chain_dir.name, args.items, args.promos):
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
