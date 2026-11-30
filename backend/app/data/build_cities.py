"""Build the city reference data: cities.csv and city_aliases.csv.

Sources (see README.md in this directory):
  * data.gov.il "רשימת ישובים בישראל" (CKAN resource 5c78e9fa-c2e2-4771-93ff-7f400a12f7ba):
    official locality list (code, Hebrew name, transliterated name). Its Hebrew spelling is the
    canonical ``name_he``.
  * CBS "קובץ יישובים" bycode<YEAR>.xlsx: code, Hebrew name, English name and ITM coordinates
    (Israeli Transverse Mercator, EPSG:2039) converted here to WGS84.

Usage:
  python build_cities.py                      # download sources, write cities.csv + city_aliases.csv
  python build_cities.py --cache-dir DIR      # keep/reuse downloaded source files in DIR
  python build_cities.py --check-samples DIR  # report Stores-file City values that do not resolve

The build uses only the standard library. ``--check-samples`` needs lxml (Stores files are
UTF-8 or UTF-16 with BOM; lxml lets the BOM/declaration decide).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
CITIES_CSV = HERE / "cities.csv"
ALIASES_CSV = HERE / "city_aliases.csv"

USER_AGENT = "Mozilla/5.0 (compatible; eifo-zol-data-build/1.0)"
GOV_API = "https://data.gov.il/api/3/action/datastore_search"
GOV_RESOURCE_ID = "5c78e9fa-c2e2-4771-93ff-7f400a12f7ba"
BYCODE_URL = (
    "https://www.cbs.gov.il/he/publications/doclib/2019/ishuvim/bycode{year}.xlsx"
)
# Newest first. Name/English name come from the newest file that has the code; coordinates
# from the newest file that has a non-empty coordinate for it. Years whose URL does not
# return an xlsx (CBS published no file at that name, e.g. 2023) are skipped with a warning.
BYCODE_YEARS = (2025, 2024, 2023, 2022, 2021)

# CBS codes 1800-1999 are statistical "areas" (מ"א / של"ש / נפת ...), not localities, and
# their names repeat across codes. They are excluded. 17xx (industrial zones, institutions)
# are real places that stores sit in and are kept.
STATISTICAL_AREA_CODES = range(1800, 2000)

# Rough bounding box of Israel and the territories CBS lists; every converted point must fit.
LAT_RANGE = (29.4, 33.4)
LON_RANGE = (34.2, 35.95)

# Manual Hebrew aliases, verified against the real Stores files (data/samples, 2026-11-29)
# and against the target code's name in the source lists.
MANUAL_NAME_ALIASES: dict[str, int] = {
    "תל אביב": 5000,  # Victory
    "תל-אביב": 5000,  # Victory
    "תל אביב יפו": 5000,
    "תל אבית יפה": 5000,  # Victory, typo
    'ת"א': 5000,
    "טירת הכרמל": 2100,  # Victory; CBS: טירת כרמל
    "מודיעין": 1200,  # Victory, Mahsani Ashuk; CBS: מודיעין-מכבים-רעות
    "טבעון": 2300,  # Victory; CBS: קרית טבעון
    "יקנעם": 240,  # Mahsani Ashuk store "יקנעם", address התמר 1 (Yokneam Illit; 241 is the moshava)
    "עפולה עילית": 7700,  # Mahsani Ashuk; Afula Illit is part of Afula
    "גבעז זאב": 3730,  # Mahsani Ashuk, typo of גבעת זאב
    "מיתרים": 1794,  # Mahsani Ashuk store "מיתרים", address דרום הר חברון 1 -> תעשיון מיתרים
    "מ.א. עמק חפר": 1745,  # Victory store "עמק חפר", address נחל אלכסנדר 3 -> פארק תעשיות עמק חפר
}

# Non-CBS numeric City values seen in the Shufersal Stores file. Not CBS codes (CBS has no
# such code in any bycode file); mapped by the store name/address in that file. Inferred.
MANUAL_CODE_ALIASES: dict[str, int] = {
    "50": 9800,  # "אקספרס גבעת עדה", address חי 67 -> בנימינה-גבעת עדה
    "1306": 1224,  # "יוניברס צור יגאל- מרכז מסחרי" -> כוכב יאיר-צור יגאל
    "10018": 1745,  # "יוניברס עמק חפר- אזור תעשיה" -> פארק תעשיות עמק חפר
    "10044": 3650,  # "BE אפרת", address זית שמן 3 -> אפרת
    "10098": 494,  # "BE דלית אל כרמל" -> דאלית אל-כרמל
}

# Store City values that mean "unknown" by contract; never aliased.
UNKNOWN_CITY_VALUES = {"", "0"}


# --------------------------------------------------------------------------- ITM -> WGS84

# EPSG:2039 (Israel 1993 / Israeli TM Grid):
# +proj=tmerc +lat_0=31.7343936111111 +lon_0=35.2045169444444 +k=1.0000067
# +x_0=219529.584 +y_0=626907.39 +ellps=GRS80
# +towgs84=-24.0024,-17.1032,-17.8444,-0.33077,-1.85269,1.66969,5.4248
_GRS80_A = 6378137.0
_GRS80_F = 1 / 298.257222101
_WGS84_A = 6378137.0
_WGS84_F = 1 / 298.257223563
_ITM_LAT0 = math.radians(31 + 44 / 60 + 3.817 / 3600)
_ITM_LON0 = math.radians(35 + 12 / 60 + 16.261 / 3600)
_ITM_K0 = 1.0000067
_ITM_FE = 219529.584
_ITM_FN = 626907.390
# Helmert, position-vector convention (as PROJ applies +towgs84): metres, arc-seconds, ppm.
_TOWGS84 = (-24.0024, -17.1032, -17.8444, -0.33077, -1.85269, 1.66969, 5.4248)


def _meridian_arc(phi: float, a: float, e2: float) -> float:
    e4, e6 = e2 * e2, e2 * e2 * e2
    return a * (
        (1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * phi
        - (3 * e2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * math.sin(2 * phi)
        + (15 * e4 / 256 + 45 * e6 / 1024) * math.sin(4 * phi)
        - (35 * e6 / 3072) * math.sin(6 * phi)
    )


def itm_to_grs80(easting: float, northing: float) -> tuple[float, float]:
    """Inverse transverse Mercator (Snyder series) on GRS80 -> (lat, lon) radians, Israel 1993."""
    a, e2 = _GRS80_A, _GRS80_F * (2 - _GRS80_F)
    e4, e6 = e2 * e2, e2 * e2 * e2
    ep2 = e2 / (1 - e2)
    m = _meridian_arc(_ITM_LAT0, a, e2) + (northing - _ITM_FN) / _ITM_K0
    mu = m / (a * (1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    phi1 = (
        mu
        + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
        + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
        + (151 * e1**3 / 96) * math.sin(6 * mu)
        + (1097 * e1**4 / 512) * math.sin(8 * mu)
    )
    sin1, cos1, tan1 = math.sin(phi1), math.cos(phi1), math.tan(phi1)
    c1 = ep2 * cos1 * cos1
    t1 = tan1 * tan1
    n1 = a / math.sqrt(1 - e2 * sin1 * sin1)
    r1 = a * (1 - e2) / (1 - e2 * sin1 * sin1) ** 1.5
    d = (easting - _ITM_FE) / (n1 * _ITM_K0)
    lat = phi1 - (n1 * tan1 / r1) * (
        d**2 / 2
        - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720
    )
    lon = (
        _ITM_LON0
        + (
            d
            - (1 + 2 * t1 + c1) * d**3 / 6
            + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120
        )
        / cos1
    )
    return lat, lon


def grs80_to_itm(lat: float, lon: float) -> tuple[float, float]:
    """Forward transverse Mercator (Snyder series), used to self-check the inverse."""
    a, e2 = _GRS80_A, _GRS80_F * (2 - _GRS80_F)
    ep2 = e2 / (1 - e2)
    sin_p, cos_p, tan_p = math.sin(lat), math.cos(lat), math.tan(lat)
    n = a / math.sqrt(1 - e2 * sin_p * sin_p)
    t = tan_p * tan_p
    c = ep2 * cos_p * cos_p
    aa = (lon - _ITM_LON0) * cos_p
    m = _meridian_arc(lat, a, e2)
    m0 = _meridian_arc(_ITM_LAT0, a, e2)
    x = (
        _ITM_K0
        * n
        * (
            aa
            + (1 - t + c) * aa**3 / 6
            + (5 - 18 * t + t * t + 72 * c - 58 * ep2) * aa**5 / 120
        )
    )
    y = _ITM_K0 * (
        m
        - m0
        + n
        * tan_p
        * (
            aa**2 / 2
            + (5 - t + 9 * c + 4 * c * c) * aa**4 / 24
            + (61 - 58 * t + t * t + 600 * c - 330 * ep2) * aa**6 / 720
        )
    )
    return x + _ITM_FE, y + _ITM_FN


def _geodetic_to_ecef(
    lat: float, lon: float, a: float, f: float
) -> tuple[float, float, float]:
    e2 = f * (2 - f)
    n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
    return (
        n * math.cos(lat) * math.cos(lon),
        n * math.cos(lat) * math.sin(lon),
        n * (1 - e2) * math.sin(lat),
    )


def _ecef_to_geodetic(
    x: float, y: float, z: float, a: float, f: float
) -> tuple[float, float]:
    e2 = f * (2 - f)
    lon = math.atan2(y, x)
    p = math.hypot(x, y)
    lat = math.atan2(z, p * (1 - e2))
    for _ in range(10):
        n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        lat = math.atan2(z + e2 * n * math.sin(lat), p)
    return lat, lon


def itm_to_wgs84(easting: float, northing: float) -> tuple[float, float]:
    """ITM metres -> (lat, lon) WGS84 degrees."""
    lat, lon = itm_to_grs80(easting, northing)
    x, y, z = _geodetic_to_ecef(lat, lon, _GRS80_A, _GRS80_F)
    tx, ty, tz, rx, ry, rz, s = _TOWGS84
    sec = math.pi / (180 * 3600)
    rx, ry, rz = rx * sec, ry * sec, rz * sec
    k = 1 + s * 1e-6
    x2 = tx + k * (x - rz * y + ry * z)
    y2 = ty + k * (rz * x + y - rx * z)
    z2 = tz + k * (-ry * x + rx * y + z)
    lat2, lon2 = _ecef_to_geodetic(x2, y2, z2, _WGS84_A, _WGS84_F)
    return math.degrees(lat2), math.degrees(lon2)


def parse_cbs_coordinate(raw: str | None) -> tuple[float, float] | None:
    """CBS 'קואורדינטות': 12 digits = E(6)+N(6) metres; 10 digits = E(5)+N(5) in tens of metres."""
    if raw is None:
        return None
    raw = raw.strip()
    if not raw:
        return None
    if not raw.isdigit():
        raise ValueError(f"unexpected CBS coordinate {raw!r}")
    if len(raw) == 12:
        return float(raw[:6]), float(raw[6:])
    if len(raw) == 10:
        return float(raw[:5]) * 10, float(raw[5:]) * 10
    raise ValueError(f"unexpected CBS coordinate length {raw!r}")


# --------------------------------------------------------------------------- download / parse


def fetch(url: str, cache_dir: Path | None, cache_name: str) -> bytes:
    if cache_dir is not None:
        cached = cache_dir / cache_name
        if cached.exists():
            return cached.read_bytes()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / cache_name).write_bytes(data)
    return data


def load_gov_records(cache_dir: Path | None) -> list[dict]:
    records: list[dict] = []
    offset, page = 0, 1000
    while True:
        url = f"{GOV_API}?resource_id={GOV_RESOURCE_ID}&limit={page}&offset={offset}"
        payload = json.loads(
            fetch(url, cache_dir, f"gov_{offset}.json").decode("utf-8")
        )
        if not payload.get("success"):
            raise RuntimeError(f"data.gov.il API error: {payload.get('error')}")
        result = payload["result"]
        batch = result["records"]
        records.extend(batch)
        offset += len(batch)
        if not batch or offset >= result["total"]:
            break
    return records


_XLSX_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _col_letters(cell_ref: str) -> str:
    return "".join(ch for ch in cell_ref if ch.isalpha())


def read_xlsx_first_sheet(data: bytes) -> list[dict[str, str | None]]:
    """Return the first worksheet as a list of {header: value} dicts (header = row 1 text)."""
    z = zipfile.ZipFile(io.BytesIO(data))
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ElementTree.fromstring(z.read("xl/sharedStrings.xml"))
        shared = ["".join(si.itertext()) for si in root.findall("m:si", _XLSX_NS)]
    sheet = ElementTree.fromstring(z.read("xl/worksheets/sheet1.xml"))
    rows: list[dict[str, str | None]] = []
    for row in sheet.findall(".//m:sheetData/m:row", _XLSX_NS):
        cells: dict[str, str | None] = {}
        for c in row.findall("m:c", _XLSX_NS):
            t = c.get("t")
            if t == "inlineStr":
                val: str | None = "".join(c.itertext())
            else:
                v = c.find("m:v", _XLSX_NS)
                val = (
                    None if v is None else (shared[int(v.text)] if t == "s" else v.text)
                )
            cells[_col_letters(c.get("r", ""))] = val
        rows.append(cells)
    if not rows:
        return []
    header = {col: (name or "").strip() for col, name in rows[0].items()}
    return [
        {header[col]: val for col, val in r.items() if col in header} for r in rows[1:]
    ]


@dataclass
class BycodeRow:
    year: int
    code: int
    name_he: str
    name_en: str | None
    itm: tuple[float, float] | None


def load_bycode(cache_dir: Path | None) -> dict[int, list[BycodeRow]]:
    """code -> rows, newest year first."""
    out: dict[int, list[BycodeRow]] = {}
    for year in BYCODE_YEARS:
        data = fetch(BYCODE_URL.format(year=year), cache_dir, f"bycode{year}.xlsx")
        if not zipfile.is_zipfile(io.BytesIO(data)):
            print(
                f"warning: bycode{year}.xlsx is not an xlsx file, skipped",
                file=sys.stderr,
            )
            continue
        for rec in read_xlsx_first_sheet(data):
            code_raw = (rec.get("סמל יישוב") or "").strip()
            if not code_raw:
                continue
            name = clean_name(rec.get("שם יישוב") or "")
            if not name:
                continue
            name_en = (rec.get("שם יישוב באנגלית") or "").strip() or None
            out.setdefault(int(code_raw), []).append(
                BycodeRow(
                    year,
                    int(code_raw),
                    name,
                    name_en,
                    parse_cbs_coordinate(rec.get("קואורדינטות")),
                )
            )
    for rows in out.values():
        rows.sort(key=lambda r: -r.year)
    return out


# --------------------------------------------------------------------------- names / aliases


def clean_name(name: str) -> str:
    """Strip CBS footnote markers ('*') and collapse whitespace."""
    return re.sub(r"\s+", " ", name.replace("*", "")).strip()


def title_case_translit(name: str) -> str:
    """'MAL'AKHE HASHLOM' -> "Mal'akhe Hashlom" (only for gov names CBS has no English for)."""

    def cap(word: str) -> str:
        return word[:1].upper() + word[1:].lower()

    return re.sub(r"[^\s\-()]+", lambda m: cap(m.group(0)), name.strip())


def spelling_variants(name: str) -> set[str]:
    """Common spelling variants of a Hebrew locality name seen in chain Stores files."""
    variants = {name}
    for _ in range(2):  # two passes so transformations combine (e.g. קריית + hyphen)
        derived: set[str] = set()
        for v in variants:
            derived.add(re.sub(r"\bקריית\b", "קרית", v))
            derived.add(re.sub(r"\bקרית\b", "קריית", v))
            derived.add(re.sub(r"\s*-\s*", "-", v))  # "תל אביב - יפו" -> "תל אביב-יפו"
            derived.add(re.sub(r"\s*-\s*", " ", v))  # "מודיעין-מכבים-רעות" -> spaces
            derived.add(re.sub(r"\s*-\s*", " - ", v))
            derived.add(re.sub(r"\s*\(\s*", " (", v).replace(" )", ")"))
            derived.add(v.replace('"', "").replace("״", ""))
        variants |= derived
    return {clean_name(v) for v in variants if clean_name(v)}


@dataclass
class City:
    code: int
    name_he: str
    name_en: str | None
    lat: float | None
    lon: float | None


def build(cache_dir: Path | None) -> tuple[list[City], dict[str, int]]:
    gov = {int(r["סמל_ישוב"]): r for r in load_gov_records(cache_dir)}
    bycode = load_bycode(cache_dir)

    codes = set(gov) | {c for c in bycode if c not in STATISTICAL_AREA_CODES}
    cities: list[City] = []
    for code in sorted(codes):
        rows = bycode.get(code, [])
        if code in gov:
            name_he = clean_name(gov[code]["שם_ישוב"])
        else:
            name_he = rows[0].name_he
        name_en = next((r.name_en for r in rows if r.name_en), None)
        if (
            name_en is None
            and code in gov
            and (gov[code].get("שם_ישוב_לועזי") or "").strip()
        ):
            name_en = title_case_translit(gov[code]["שם_ישוב_לועזי"])
        itm = next((r.itm for r in rows if r.itm), None)
        lat = lon = None
        if itm is not None:
            lat, lon = itm_to_wgs84(*itm)
            if not (
                LAT_RANGE[0] <= lat <= LAT_RANGE[1]
                and LON_RANGE[0] <= lon <= LON_RANGE[1]
            ):
                raise ValueError(
                    f"code {code} {name_he}: point {lat},{lon} outside Israel"
                )
        cities.append(City(code, name_he, name_en, lat, lon))

    by_name: dict[str, int] = {}
    for c in cities:
        if c.name_he in by_name:
            raise ValueError(
                f"duplicate name_he {c.name_he!r}: {by_name[c.name_he]} and {c.code}"
            )
        by_name[c.name_he] = c.code
    city_codes = {c.code for c in cities}

    # Automatic aliases: CBS spellings that differ from the gov spelling, and spelling variants.
    candidates: dict[str, set[int]] = {}
    for c in cities:
        sources = {c.name_he} | {r.name_he for r in bycode.get(c.code, [])}
        for src in sources:
            for v in spelling_variants(src):
                if v != c.name_he:
                    candidates.setdefault(v, set()).add(c.code)
    aliases: dict[str, int] = {}
    for alias, targets in candidates.items():
        if alias in by_name or len(targets) != 1:
            continue  # would shadow a real locality name, or ambiguous
        aliases[alias] = next(iter(targets))

    # Manual aliases must be consistent; a conflict is a build error, not a silent drop.
    for alias, code in {**MANUAL_NAME_ALIASES, **MANUAL_CODE_ALIASES}.items():
        if code not in city_codes:
            raise ValueError(f"manual alias {alias!r} -> unknown code {code}")
        if alias in by_name:
            raise ValueError(
                f"manual alias {alias!r} equals a real name_he ({by_name[alias]})"
            )
        if alias.isdigit() and int(alias) in city_codes:
            raise ValueError(f"manual code alias {alias!r} is a real city code")
        if alias in aliases and aliases[alias] != code:
            raise ValueError(
                f"manual alias {alias!r} -> {code} conflicts with auto {aliases[alias]}"
            )
        aliases[alias] = code

    self_check()
    return cities, aliases


def self_check() -> None:
    """Round-trip the TM math and check known city centres; fail the build if off."""
    for e, n in (
        (219529.584, 626907.39),
        (180263, 664864),
        (194136, 385051),
        (257000, 790000),
    ):
        lat, lon = itm_to_grs80(e, n)
        e2, n2 = grs80_to_itm(lat, lon)
        if abs(e2 - e) > 0.01 or abs(n2 - n) > 0.01:
            raise AssertionError(f"TM round trip failed at {e},{n}: {e2},{n2}")
        wlat, wlon = itm_to_wgs84(e, n)
        shift_m = math.hypot(
            (wlat - math.degrees(lat)) * 111_000, (wlon - math.degrees(lon)) * 94_000
        )
        if shift_m > 150:
            raise AssertionError(f"datum shift {shift_m:.0f} m is implausible")
    known = {  # ITM from CBS bycode2025 -> expected WGS84 (approximate, ±0.02°)
        "Jerusalem": ((220975, 632346), (31.78, 35.22)),
        "Tel Aviv": ((180263, 664864), (32.08, 34.78)),
        "Eilat": ((194136, 385051), (29.55, 34.95)),
    }
    for label, ((e, n), (elat, elon)) in known.items():
        lat, lon = itm_to_wgs84(e, n)
        if abs(lat - elat) > 0.02 or abs(lon - elon) > 0.02:
            raise AssertionError(
                f"{label}: got {lat:.4f},{lon:.4f}, expected ~{elat},{elon}"
            )


def write_outputs(cities: list[City], aliases: dict[str, int]) -> None:
    with CITIES_CSV.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["code", "name_he", "name_en", "lat", "lon"])
        for c in cities:
            w.writerow(
                [
                    c.code,
                    c.name_he,
                    c.name_en or "",
                    "" if c.lat is None else f"{c.lat:.6f}",
                    "" if c.lon is None else f"{c.lon:.6f}",
                ]
            )
    with ALIASES_CSV.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["alias", "code"])
        for alias in sorted(aliases):
            w.writerow([alias, aliases[alias]])


# --------------------------------------------------------------------------- sample coverage


def load_written() -> tuple[dict[int, str], dict[str, int], dict[str, int]]:
    with CITIES_CSV.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    codes = {int(r["code"]): r["name_he"] for r in rows}
    names = {r["name_he"]: int(r["code"]) for r in rows}
    with ALIASES_CSV.open(encoding="utf-8", newline="") as fh:
        aliases = {r["alias"]: int(r["code"]) for r in csv.DictReader(fh)}
    return codes, names, aliases


def resolve(
    raw: str, codes: dict[int, str], names: dict[str, int], aliases: dict[str, int]
) -> int | None:
    """Reference lookup order: CBS code, exact name_he, alias (aliases also hold digit strings)."""
    value = clean_name(raw)
    if value in UNKNOWN_CITY_VALUES:
        return None
    if value.isdigit() and int(value) in codes:
        return int(value)
    if value in names:
        return names[value]
    return aliases.get(value)


def check_samples(samples_dir: Path) -> int:
    from lxml import etree  # dev-only dependency, present in the project venv

    codes, names, aliases = load_written()
    unmapped = 0
    files = sorted(samples_dir.glob("*/Stores*"))
    if not files:
        print(f"no Stores files under {samples_dir}", file=sys.stderr)
        return 2
    for path in files:
        tree = etree.parse(str(path), etree.XMLParser(recover=True, huge_tree=True))
        total = resolved = 0
        for el in tree.iter():
            if (
                not isinstance(el.tag, str)
                or etree.QName(el).localname.lower() != "store"
            ):
                continue
            fields = {
                etree.QName(c).localname.lower(): (c.text or "").strip()
                for c in el
                if isinstance(c.tag, str)
            }
            total += 1
            city = fields.get("city", "")
            code = resolve(city, codes, names, aliases)
            if code is not None:
                resolved += 1
                continue
            unmapped += 1
            print(
                f"UNMAPPED {path.parent.name}: city={city!r} store={fields.get('storeid', '')} "
                f"name={fields.get('storename', '')!r} address={fields.get('address', '')!r}"
            )
        print(f"{path.parent.name}: {resolved}/{total} stores resolved")
    print(f"total unmapped stores: {unmapped}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--cache-dir", type=Path, help="store/reuse downloaded source files here"
    )
    parser.add_argument(
        "--check-samples",
        type=Path,
        metavar="DIR",
        help="check Stores files in DIR/<Chain>/",
    )
    args = parser.parse_args()
    if args.check_samples:
        return check_samples(args.check_samples)
    cities, aliases = build(args.cache_dir)
    write_outputs(cities, aliases)
    with_geo = sum(1 for c in cities if c.lat is not None)
    print(f"wrote {len(cities)} cities ({with_geo} with coordinates) to {CITIES_CSV}")
    print(f"wrote {len(aliases)} aliases to {ALIASES_CSV}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
