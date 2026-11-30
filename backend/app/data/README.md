# City reference data

Files:

| File | What | Loaded by |
|---|---|---|
| `cities.csv` | `code,name_he,name_en,lat,lon`, one row per locality (UTF-8, no BOM) | `alembic/versions/0002_seed_cities.py` → `cities` |
| `city_aliases.csv` | `alias,code`: other spellings and non-CBS codes → CBS code | same migration → `city_aliases` |
| `build_cities.py` | rebuilds both CSVs from the sources below; `--check-samples` checks coverage | run by hand |

Both CSVs are generated. Don't edit them by hand. Change `build_cities.py` (for example `MANUAL_NAME_ALIASES`), rebuild, and ship the new data in a new Alembic data migration. 0002 is only applied once.

## Sources

1. **data.gov.il, "רשימת ישובים בישראל"** (dataset `citiesandsettelments`, CKAN resource `5c78e9fa-c2e2-4771-93ff-7f400a12f7ba`), fetched through `https://data.gov.il/api/3/action/datastore_search`.
   - Publisher on data.gov.il: רשות האוכלוסין וההגירה. The codes are the CBS locality codes (סמל יישוב).
   - License as stated by CKAN `package_show` on 2026-11-29: `license_id=other-open`, "Other (Open)".
   - It provides the code, the Hebrew name and a transliterated name. **Its Hebrew spelling is the canonical `name_he`.** It matches what the chains send (for example "קרית גת", which CBS spells "קריית גת").
2. **Central Bureau of Statistics (הלשכה המרכזית לסטטיסטיקה), "קובץ יישובים"**, `https://www.cbs.gov.il/he/publications/doclib/2019/ishuvim/bycode<YEAR>.xlsx`. The build tries 2025, 2024, 2023, 2022 and 2021. The 2023 URL does not return an xlsx file and is skipped.
   - It provides the English name (`שם יישוב באנגלית`), the CBS Hebrew spelling and the coordinates (`קואורדינטות`).
   - Name and English name come from the newest year that has the code. Coordinates come from the newest year with a non-empty value.
   - Source: Central Bureau of Statistics, Israel. CBS license not verified (2026-11-29). Attribute CBS as the source wherever the data is shown.

No personal data is fetched. Requests use a generic User-Agent.

## How the table is built

- **Rows:** every code in the data.gov.il list, plus every code in CBS bycode except 1800–1999.
  - Codes 1800–1999 are statistical areas (`מ"א`, `של"ש`, `נפת ...`), not localities, and their names repeat across codes.
  - 17xx codes (industrial zones, institutions such as `פארק תעשיות עמק חפר` 1745 and `תעשיון מיתרים` 1794) are kept because stores sit in them.
  - Trailing `*` footnote markers are stripped from names.
  - The build fails if two rows share a `name_he`.
- **name_en:** the CBS English name. If CBS has none, the data.gov.il transliteration is used, title-cased. Otherwise it is empty.
- **Coordinates:**
  - CBS gives ITM (Israel 1993 / Israeli TM Grid, EPSG:2039) as 12 digits, E(6)+N(6) in metres, or 10 digits, E(5)+N(5) in units of 10 m.
  - `build_cities.py` converts them to WGS84 using only the standard library: an inverse transverse Mercator on GRS80, then the EPSG:2039 `+towgs84` Helmert shift.
  - Checked against PROJ (pyproj, EPSG:2039 → EPSG:4326) on six points across the country: the difference was 0.6–2.6 m.
  - The build also checks the TM round trip, known city centres and an Israel bounding box.
  - The point is the CBS locality reference point (a centroid), not a store address.
  - 25 codes have no coordinates in any bycode file (`lat`/`lon` empty → `geom` NULL). They are mostly new localities and Hebron (3400).

## Aliases (`city_aliases.csv`)

- **Automatic:**
  - the CBS spellings that differ from data.gov.il (`קריית`/`קרית`, `הרצלייה`/`הרצליה`, `תל אביב -יפו`, ...)
  - spelling variants: `קריית`↔`קרית`, hyphen spacing (`תל אביב - יפו` / `תל אביב-יפו` / `תל אביב יפו`), quotes removed (`חמ"ד` → `חמד`)
  - A variant is dropped if it equals a real `name_he` or would point to two codes.
- **Manual Hebrew aliases** (`MANUAL_NAME_ALIASES`), each taken from a real Stores file in `data/samples` (2026-11-29):

  | Alias | Target | Seen in |
  |---|---|---|
  | `תל אביב`, `תל-אביב`, `תל אבית יפה` | 5000 | Victory |
  | `טירת הכרמל` | 2100 | Victory |
  | `מודיעין` | 1200 | Victory, Mahsani Ashuk |
  | `טבעון` | 2300 | Victory |
  | `מ.א. עמק חפר` | 1745 | Victory, store address נחל אלכסנדר 3 |
  | `יקנעם` | 240 יקנעם עילית | Mahsani Ashuk; 241 is the moshava |
  | `עפולה עילית` | 7700 | Mahsani Ashuk |
  | `גבעז זאב` | 3730, a typo | Mahsani Ashuk |
  | `מיתרים` | 1794 | Mahsani Ashuk, address דרום הר חברון 1 |

- **Manual numeric aliases** (`MANUAL_CODE_ALIASES`). Shufersal sends these City values, and none of them is a CBS code. **They are inferred from the store name and address in Shufersal's Stores file, not taken from CBS:**

  | City value | Target | Store |
  |---|---|---|
  | `50` | 9800 בנימינה-גבעת עדה | "אקספרס גבעת עדה" |
  | `1306` | 1224 כוכב יאיר-צור יגאל | "יוניברס צור יגאל" |
  | `10018` | 1745 פארק תעשיות עמק חפר | "יוניברס עמק חפר- אזור תעשיה" |
  | `10044` | 3650 אפרת | "BE אפרת" |
  | `10098` | 494 דאלית אל-כרמל | "BE דלית אל כרמל" |

- `""` and `"0"` mean "unknown" and are never aliased.

Resolution order for a Stores `City` value: numeric CBS code in `cities` → exact `name_he` → `city_aliases`. Aliases are checked for digit strings too.

## Rebuild and check

```bash
python backend/app/data/build_cities.py --cache-dir /tmp/cities-src
python backend/app/data/build_cities.py --check-samples data/samples
```

The coverage result on 2026-11-29: every non-empty, non-zero City value in the six phase-1 Stores samples resolves. The unresolved stores are the ones whose City is `""` or `0`:
- Yohananof: all 51 stores (`0`)
- Rami Levy: 3 (`0`)
- Shufersal: 2
- Victory: 2
- Mahsani Ashuk: 3

These need a fallback that matches city names in the store name or address. That belongs to the parser.
