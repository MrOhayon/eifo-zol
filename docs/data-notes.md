# Data notes: what the price-transparency files really contain

Recon done 2026-11-29 against full-size files in `data/samples/<Chain>/` (gitignored). Every number below was counted from those files with lxml. Open decisions for the owner are in `docs/open-questions.md`.

## 1. Sources

| What | Where | Status |
|---|---|---|
| Regulations: תקנות קידום התחרות בענף המזון (שקיפות מחירים), התשע"ה-2014, ק"ת 7442, 20.11.2014, p. 218 | https://olaw.org.il/takanot/takanot-7442.pdf · readable text: https://he.wikisource.org/wiki/תקנות_קידום_תחרות_בענף_המזון_(שקיפות_מחירים) · Nevo (current version as of 27-08-2025, no later amendment listed): https://www.nevo.co.il/law_html/law00/135376.htm | **Binding.** Schedules 1–4 define the fields and codes. |
| Consumer Protection and Fair Trade Authority guidance: "הנחיות בעניין תקנות קידום התחרות בענף המזון (שקיפות מחירים), התשע"ה-2014" (7 pages, addressed to the large retailers' CEOs) | https://www.chamber.org.il/media/148016/1002.pdf | **Recommendations**, marked "מומלץ". This is where the English XML tag names, 13-digit chain codes, `DiscountType` and `AdditionalRestrictions` sub-fields come from. Not binding, and it is the reason chains differ. |
| List of retailers and their portals | https://www.gov.il/he/pages/cpfta_prices_regulations (last updated 12.08.2026) | Mahsani Ashuk → `https://laibcatalog.co.il/mshuk/index.html`; Victory → `https://laibcatalog.co.il/victory/index.html`; Yohananof, Rami Levy → `url.publishedprices.co.il` (user `yohananof` / `RamiLevi`, empty password); Carrefour → `https://prices.carrefour.co.il/` (the page lists it as "קרפור/ ביתן אונליין"); Shufersal → `http://prices.shufersal.co.il/`. |
| Scraper library | `.venv/Lib/site-packages/il_supermarket_scarper` (il-supermarket-scraper 1.1.3) | Code paths cited per section. |

### 1.1 Spec values (regulations, Schedules 1–4)

| Field (XML tag) | Spec values | Source |
|---|---|---|
| `StoreType` (סוג החנות) | `1` = פיסי (physical), `2` = מקוון (online), `3` = פיסי מקוון (physical and online) | Schedule 1 |
| `Address` | "כתובת החנות ובחנות מקוונת – כתובת אתר האינטרנט": for an online store, the address field holds the website URL | Schedule 1 |
| `ItemType` (ברקוד פנימי) | `0` = internal chain code, `1` = other (the barcode printed on the product) | Schedules 2, 3 |
| `ItemCode` | The printed barcode. If there is none, the chain's internal code. For weighted goods, the internal code's unit is 1 kg / 1 l / 1 m. | Schedule 2 |
| `AllowDiscount` (האם המצרך משתתף במבצע) | `0` = no, `1` = yes. It flags whether the item is in a promotion. It is **not** "may be discounted". | Schedule 2 |
| `ItemStatus` (סטטוס רשומה) | `0` = remove (discontinued), `1` = price update, `2` = new item | Schedule 2 |
| `bIsWeighted` | `0` = not weighted, `1` = weighted | Guidance p. 4 |
| `RewardType` (קוד מבצע) | Schedule 4. The examples are quoted because they matter. 0 = no promotion; 1 = "הנחה המותנית ברכישת כמות" (e.g. 3 identical items for X ₪, up to X kg at price Y); 2 = percent discount; 3 = amount off one item; 4 = conditional on a minimum basket amount; 5 = chain club discount; 6 = conditional on buying other specific products; 7 = 2nd/3rd identical item free (X+X, X+2X); 8 = 2nd identical item discounted; 9 = 2nd non-identical item discounted; 10 = "אוסף מוצרים בהנחה" (X+Y at a reduced price, 3 different items for 10 ₪); 11 = other (free text) | Schedule 4 |
| `AllowMultipleDiscounts` (כפל מבצעים) | `0` = no stacking, `1` = stacking allowed (including the club discount) | Schedule 3 |
| `ClubId` (האוכלוסייה שאליה מכוון המבצע) | `0` = none (everyone), `1` = club, `2` = the chain's credit card, `3` = other. Promotions for the retailer's employees or for commercial customers are **excluded** from the file. The guidance clarifies 0 as "המבצע הוא לכלל הציבור כולל כל המועדונים" and 1 as only the chain's own club. More than one value is allowed in a file. | Schedule 3 + guidance p. 6 |
| `MinQty` | Minimum quantity to qualify ("המבצע יחול אם צרכן יקנה 2") | Schedule 3 |
| `MaxQty` | Purchase cap within the promotion | Schedule 3 |
| `DiscountRate` (שיעור ההנחה) | "במאיות אחוזים, אם ניתן לחישוב" (hundredths of a percent, when computable) | Schedule 3 |
| `DiscountType` | `0` = percent, `1` = amount | Guidance only (p. 6) |
| `DiscountedPrice` (המחיר הכולל של המבצע) | **The total price of the promotion.** The guidance adds: when there is no total price (e.g. 1+1 on the cheaper of two non-identical items), omit the field. | Schedule 3 + guidance p. 2 §9ה |
| `DiscountedPricePerMida` | Unit-measure price after the promotion, for promotions on identical products | Schedule 3 |
| `IsGiftItem` | `0` = no, `1` = yes | Guidance p. 5 |
| `AdditionalRestrictions` | Recommended sub-fields `AdditionalIsCoupon` 0/1, `AdditionalGiftCount`, `AdditionalIsTotal` 0/1, `AdditionalMinBasketAmount`, `AdditionalIsActive` 0/1 | Guidance p. 7 |
| File names | `Stores<chain13>-<SSS>-<YYYYMMDDHHMM>.xml`, `Price…`, `Promo…`, with `Full` in full files | Guidance p. 3 (recommended) |

The spec defines no StoreType value for an empty field, and no RewardType 12. Both occur in the real files (sections 3 and 4).

## 2. Per-chain file format

All sample files parse with `lxml.etree.parse(path)` straight from bytes, including UTF-16 without a declaration (lxml detects the BOM). Tag case differs, so match on the lowercased local name.

| Chain (scraper) | Chain code | Stores file | PriceFull / PromoFull | Root | Tag-case quirks |
|---|---|---|---|---|---|
| Shufersal (`SHUFERSAL`) | 7290027600007 | UTF-8 **with BOM and** `<?xml … encoding="UTF-8"?>` | UTF-8 BOM, no declaration | Stores: **`<Chain>`**; Price/Promo: `<Root>` | `SubChainID`, `ZIPCode`. In Stores, SubChainID is unpadded (`1`, `15`); the price header has `001`. |
| Rami Levy (`RAMI_LEVY`) | 7290058140886 | **UTF-16 LE BOM**, no declaration | UTF-8 BOM | `<Root>` | `SubChainID`, `ZIPCode` (empty on store 039) |
| Yohananof (`YOHANANOF`) | 7290803800003 | **UTF-16 LE BOM**, served as a plain `.xml` on the FTP (not gz) | UTF-8 BOM | `<Root>` | `ZIPCode`. A legacy PromoFull layout exists (section 2.1). |
| Carrefour / Yeinot Bitan (`YAYNO_BITAN_AND_CARREFOUR`) | 7290055700007 | **UTF-16 LE BOM** | UTF-8 BOM | `<Root>` | `SubChainID`, `ZIPCode` |
| Victory (`VICTORY_NEW_SOURCE`) | 7290696200003 | UTF-8, **no BOM, no declaration** | UTF-8, no BOM, no declaration, CRLF | `<Root>` | **`SubChainId`**, **`ZipCode`** in Stores |
| Mahsani Ashuk (`MAHSANI_ASHUK_NEW_SOURCE`) | 7290661400001 | UTF-8, no BOM, no declaration | UTF-8, no BOM, no declaration, CRLF | `<Root>` | **`SubChainId`**, **`ZipCode`** in Stores |

Item and promotion element layout (from the tag inventory):
- **PriceFull, all six:** `Root/{ChainID,SubChainID,StoreID,BikoretNo}`, then `Root/Items/Item/{PriceUpdateTime, ItemCode, LastSaleDateTime, ItemType, ItemName, ManufactureName, ManufactureCountry, ManufactureItemDescription, UnitQty, Quantity, UnitOfMeasure, bIsWeighted, QtyInPackage, ItemPrice, UnitOfMeasurePrice, AllowDiscount, ItemStatus}`. The tag names are `ManufactureName` and `PriceUpdateTime`, not the spec's `ManufacturerName` and `PriceUpdateDate`.
- **PromoFull, all six (current files):** `Root/Promotions/Promotion/{PromotionUpdateTime, AllowMultipleDiscounts, PromotionID, PromotionDescription, PromotionStartDateTime, PromotionEndDateTime, PromotionStartHour, PromotionEndHour, PromotionDays, RedemptionLimit, MinNoOfItemOffered, ClubID, IsGiftItem, AdditionalIsCoupon, AdditionalRestrictions, Remarks, Groups/Group/{GroupID, MinPurchaseAmount, DiscountType, PromotionItems/PromotionItem/{ItemCode, ItemType, RewardType, MinQty, MaxQty, DiscountRate, DiscountedPrice, DiscountedPricePerMida, bIsWeighted}}}`.
  - **RewardType, MinQty, MaxQty, DiscountRate and DiscountedPrice are per PromotionItem**, not per Promotion.
  - A Promotion can have several Groups.
  - `ClubID` is per Promotion, a single text value.
  - Shufersal and Yohananof sometimes omit `MaxQty`. Carrefour sometimes leaves `MinQty` empty.
- **Dates:** ISO `2026-11-18T00:00:00.000` (Rami, Carrefour, Victory, Mahsani) or `2025-12-28T07:44:00` (Shufersal, Yohananof price). `PromotionStartHour` and `PromotionEndHour` are empty in every current file; the time is inside `*DateTime`.

### 2.1 Yohananof PromoFull: legacy vs current
- The FTP (`url.retail.publishedprices.co.il`, user `yohananof`) holds 51 PromoFull files:
  - 47 current files `PromoFull7290803800003-000-<store>-20261129-004032.gz`, dated 2026-11-28 22:51 UTC.
  - 4 stale legacy files `PromoFull0000000000000-00-1-<YYYYMMDDHHMM>.gz` dated 2024-11-01, 2025-06-23, 2026-01-22 and 2026-02-06.
- `limit=1` picked the oldest legacy file.
- **Current files use the standard layout above.** Fetched: `data/samples/Yohananof/PromoFull7290803800003-000-001-20261129-004032.xml`, the same store and run as the PriceFull sample.
- The legacy layout appears only in the `0000000000000` files:
  - `XmlDocVersion=19`, `ChainId`, `SubChainId`, `StoreId`, `DllVerNo`.
  - `Promotion/{PromotionId, PromotionUpdateDate, PromotionStartDate, PromotionStartHour, PromotionEndDate, PromotionEndHour, RewardType, MinQty, DiscountedPrice, …, PromotionItems/Item/{ItemCode, ItemType, IsGiftItem}, Clubs/ClubId}`.
  - Here RewardType, MinQty and DiscountedPrice are per Promotion, and `DiscountRate` is in true hundredths of a percent (`10000` = 100%).
  - The legacy files cover stores 033 (2024 file) and 017 (2026-02-06 file). Both stores also have current standard PromoFull files from today, so **the legacy files are superseded. Skip any file whose chain code is `0000000000000`.**
- `docs/contracts.md` §2 says Yohananof PromoFull uses a different layout. That is true only of these stale files.

### 2.2 File name patterns (live listings, 2026-11-29)
- Shufersal (Azure blob behind `prices.shufersal.co.il`): `PriceFull7290027600007-001-036-20261129-030000.gz`, `PromoFull…`, `Stores7290027600007-000-20261129-020.xml`. The pattern is `<chain>-<subchain>-<store>-<YYYYMMDD>-<HHMMSS>`.
- publishedprices (Rami Levy, Yohananof): `PriceFull<chain>-<sub3>-<store3>-YYYYMMDD-HHMMSS.gz`, `Stores<chain>-000-YYYYMMDD-HHMMSS.xml`. Yohananof's sub-chain is `000`.
- Carrefour: `PriceFull7290055700007-001-002-20261129-130547.gz`, `Stores7290055700007-000-20261129-000100`.
- laibcatalog (Victory, Mahsani):
  - `Stores<chain>-000-<YYYYMMDDHHMMSS>-<HHMMSS>.gz`, where the 14-digit stamp is followed by a repeated time.
  - `PriceFull<chain>-<sub3>-<store3>-YYYYMMDD-HHMMSS.gz`.
  - For Mahsani the `<sub3>` in the name is the store's sub-chain (001–004), so the same chain spans four prefixes.
  - laibcatalog often lists two Stores files a second apart (`…060100-060100` and `…060059-060059`). Take the newest.

## 3. Stores: StoreType and online identification

Counted from each chain's Stores file:

| Chain | Stores | StoreType counts | Online stores (StoreID, name, Address) | Identifiable? |
|---|---|---|---|---|
| Shufersal | 418 (11 sub-chains) | `1`: 417, `2`: 1 | 413 "שופרסל ONLINE", `WWW.SHUFERSAL.CO.IL` | Yes, StoreType=2 + URL address |
| Rami Levy | 99 | `1`: 98, `2`: 1 | 039 "מרלוג אינטרנט", `https://www.rami-levy.co.il/he` | Yes |
| Carrefour | 147 | `1`: 144, `2`: 3 | 471 "קרפור אונליין כפר סבא @ קרפור (5304)" `https://www.carrefour.co.il`; 472 "@ יהלומים ביתן (9032)" `https://www.ybitan.co.il`; 473 "כפר סבא @ קוויק" `https://www.quik.co.il` | Yes. Three brands (Carrefour, Yeinot Bitan, Quik) under one chain code. |
| Victory | 70 | `1`: 67, `2`: 1, `3`: 1, **empty**: 1 | 097 "אינטרנט", `victoryonline.co.` (truncated at 50 chars, as the spec allows) | Online yes. 077 "לוד נתב"ג" is `3`; 089 "מלחה" has an empty StoreType. |
| Yohananof | 51 | `1`: 50, `2`: 1 | 150 "הדרים פיקאפ", empty address, City `0` | StoreType=2 says online, but the name says pickup point (open question) |
| Mahsani Ashuk | 72 (sub-chains 001, 002, 003 ×2, 004) | `1`: 65, `2`: 4, `3`: 3 | 096 "96 אינטרנט אילת", 097 "97 אינטרנט" (no address); **also type 2:** 020 "20 להבים" (מרכז מסחרי להבים 1) and 011 "11 עין יהב" (ד.נ.ערבה) | **Not reliable.** Two physical branches are marked online. Some type-1 stores have "http" fragments glued into Address (051, 058). |

Rules that follow from the evidence:
- `StoreType=2` → `channel='online'` for Shufersal, Rami Levy, Carrefour and Victory. For Mahsani and Yohananof, see open questions.
- `StoreType=3` (physical and online) and an empty StoreType have no slot in the `store`/`online` model; see open questions. Until decided, use `channel='store'` and keep `store_type` raw. These stores have a physical address.
- The spec puts the website URL in `Address` for online stores. Shufersal, Rami Levy, Carrefour and Victory follow it, so do not geocode `Address` when `StoreType=2`.

Other Stores-file facts:
- **City:**
  - CBS numeric codes in Shufersal (2 empty), Rami Levy and Carrefour.
  - Hebrew names in Victory (2 empty) and Mahsani (3 empty).
  - **Yohananof has `0` for all 51 stores**, so the city must come from the store name or address.
- Mahsani has two `<SubChain>` elements with `SubChainId=003`: one named "מחסני השוק בשבילך" with 28 stores, one with an empty name and 2 stores.
- `LastUpdateDate` in Victory and Mahsani is months old (2026-06-17, 2026-06-30) even though the file is regenerated daily.

## 4. PriceFull facts

| Chain (sample store) | Items | ItemType | AllowDiscount | ItemStatus | Notes |
|---|---|---|---|---|---|
| Shufersal 036 | 5,748 | 1: 5,745, 0: 3 | 1: 5,721, 0: 27 | empty | QtyInPackage `0` on 2,040 items |
| Rami Levy 001 | 12,873 | **1: 12,873 (all)** | 1: all | empty | 440 codes of 8–12 digits also typed 1. QtyInPackage `לא ידוע` everywhere. Internal-looking 729… codes such as 7290000000236 (blueberries) are typed 1. |
| Yohananof 001 | 10,727 | 1: 10,316, 0: 411 | 1: all | empty | QtyInPackage `0` everywhere |
| Carrefour 002 | 5,787 | 1: 5,660, 0: 127 | 1: 5,764, 0: 23 | empty | QtyInPackage `לא ידוע`; UnitQty `לא ידוע` on 529 items |
| Victory 009 | 8,202 | 1: 7,436, 0: 766 | **0: 5,863**, 1: 2,339 | empty | Some real EAN-8 codes are typed 0 (e.g. 40084107 Kinder) |
| Mahsani 001 (physical) | 13,325 | 1: 10,820, 0: 2,505 | **0: 8,950**, 1: 4,375 | empty | |
| Mahsani 097 (online) | 12,478 | 1: 10,471, 0: 2,007 | 0: 7,667, 1: 4,811 | empty | |

- **AllowDiscount** means "in a promotion today", per the spec, and the data agree. Items that appear in the same store's PromoFull have AllowDiscount=1:
  - Mahsani 001: 4,375 / 4,375; Mahsani 097: 4,803 / 4,804.
  - Victory: 2,119 / 2,119.
  - Yohananof: 4,057 / 4,057 joined.
  - Rami Levy: all joined items.
  - Shufersal: 2,916 vs 26 with 0. Carrefour: 2,034 vs 23 with 0.

  It is informational only. Never use it to block a promotion.
- **ItemStatus is empty in all six chains.** Ignore it.
- **ItemType vs. the locked product-key rule.** The rule (ItemType 1 = global barcode) holds in bulk, with two leaks:
  - Rami Levy marks everything 1, including its own short and 729-prefixed internal codes.
  - Victory and Mahsani mark some real EAN-8 barcodes 0.

  See open questions.
- **Unit fields are free text.**
  - `UnitQty` holds the unit name (גרם / מיליליטר / קילוגרם / ליטר / יחידות / מטרים / `לא ידוע` / empty).
  - `Quantity` is the number.
  - `UnitOfMeasure` comes in both orders (`100 גרם`, `גרם 100`), glued (`1קילוגרם`), or with a U+200E LRM character (`1‎ קילוגרם`, 801 Mahsani items).
  - Strip U+200E/U+200F and whitespace before matching.
- Weighted items (`bIsWeighted=1`) are priced per kg. Their `ItemCode` is usually internal (ItemType 0) or a 7-digit scale code.

## 5. PromoFull facts and DiscountedPrice semantics

### 5.1 Value distributions (per PromotionItem unless noted)

| Chain (store) | Promotions / items | RewardType | ClubID raw values (per Promotion) | DiscountType | DiscountRate unit |
|---|---|---|---|---|---|
| Shufersal (036) | 1,126 / 6,695 | 0: 2,798, 10: 1,814, 2: 1,155, 3: 507, **12: 262**, 1: 159 | `0 - כלל הלקוחות` ×1,125, `2 - מועדון אשראי של הקמעונאי` ×1 (RewardType 12, "SBOX מבצע כרטיס אשראי…", no price) | 1: 2,780, 0: 1,219, missing: rest | percent (`5`, `25`) |
| Rami Levy (001) | 2,762 / 14,213 | 3: 7,197, 10: 5,498, 2: 673, 0: 579, 1: 266 | `0` ×2,752 plus 10 expression values, e.g. `(1=מועדון חברתי|1=מועדון שיווק השקמה|1=מועדון לקוחות אשראי|1=מועדון נטען|1=לקוחות ארנק)` and `((2=מועדון לקוחות אשראי))&(3=תווי זיכוי מימוש|3=מולטיפס תו רמי לוי|3=עיגול אגורות)` | 1: 3,476, 0: 1,890 | percent (`19.46`) |
| Carrefour (002) | 1,634 / 8,876 | 2: 3,221, 10: 2,764, 3: 2,098, **12: 468**, 1: 182, 0: 143 | `0` ×1,542, `(2=מועדון קרפור אשראי|2=מועדון אפליקציה)` ×51, `2=מועדון קרפור אשראי` ×27, **`(0=מועדון קרפור אשראי|0=מועדון אפליקציה)` ×14** | 0: 3,850, 1: 470 | percent (`20.00`) |
| Victory (009) | 2,127 / 2,151 | 10: 1,809, 3: 161, 1: 154, 0: 27 | `0` ×2,119, `2` ×8 ("… מקס ויקטורי") | 0: 20, 1: 16 | percent, with its own formula (5.2) |
| Yohananof (001, current) | 1,382 / 4,307 | 10: 3,024, 3: 981, 1: 231, 0: 54, 2: 17 | `0 - כלל הלקוחות` ×1,370, **`1 - מועדון עובדים` ×12** (descriptions "מבצע מועדון …") | 0: 26 | percent (`20`) |
| Yohananof (legacy 033, 2024) | 973 / 5,055 | 1: 4,912, 9: 119, 2: 24 (per Promotion) | `0` ×958, `5` ×15 | 0: 143 | **hundredths** (`10000`) |
| Mahsani (001 physical) | 4,407 / 5,022 | 10: 2,866, 3: 687, 2: 644, 0: 551, 1: 273, 6: 1 | `0` ×3,670, **`1` ×642 = "****שטראוס 15% הנחה עובדים"** (employee discount), `2` ×95 ("W CARD/…" credit-card club) | 0: 1,258 | percent, laibcatalog formula |
| Mahsani (097 online) | 4,897 / 5,507 | 10: 3,004, 3: 1,024, 2: 647, 0: 532, 1: 298, 6: 2 | `0` ×4,151, `1` ×746 | 0: 1,265, 1: 1 | same |

Findings:
- **Chains do not use RewardType the way Schedule 4 defines it.**
  - All six use `10` for "N identical items for X ₪" (the spec has that under 1) and `3` for a plain fixed promo price.
  - `12` (Shufersal credit-card SBOX; Carrefour "גימלאי 50 ש ח מתנה לחג") does not exist in the spec.
  - Store `reward_type` raw. Do not branch pricing logic on it.
- **ClubID formats.** Parse each alternative's leading integer:
  - Bare `0`/`1`/`2` (Victory, Mahsani, Rami, Carrefour).
  - `N - <label>` (Shufersal, Yohananof).
  - `N=<label>`, optionally in `( | )`, and Rami's `((..))&(..)` compound, where the `3=` part lists payment means.

  The spec and the authority's guidance agree that `0` = everyone, so `club_only = any code in {1,2,3}`. Exceptions:
  - **Mahsani `1` = "…הנחה עובדים"** and **Yohananof `1 - מועדון עובדים`** are labelled as employee clubs. The regulation excludes employee promotions from the file (open question).
  - **Carrefour `(0=מועדון קרפור אשראי|0=מועדון אפליקציה)`** is code 0 with club names (open question).
- **IsGiftItem is not a 0/1 flag in any current file.**
  - Mahsani, Victory, Rami Levy and Carrefour put a MinQty-like number in it: it equals MinQty on 4,632 / 5,022, 2,076 / 2,151, 8,858 / 14,213 and 4,520 / 8,876 items.
  - Shufersal and Yohananof leave it empty or use `0.5`, `1.5`, `2.0`.
  - **`promotions.is_gift` cannot be read from IsGiftItem.** A gift or coupon shows up as `DiscountedPrice=0` with `DiscountRate=100`.
- **AdditionalIsCoupon** is `0`/`1` everywhere. Coupon promotions need a coupon, so they are not shelf prices.
- **Odd MinQty values:**
  - Rami Levy `5990` (85 items) is "קנה ב-59.90 ש"ח … קבל כוסות מתנה", a ₪59.90 basket threshold.
  - Carrefour `10000` is "ביטול תוספת הובלה מיוחדת".
  - Mahsani `500` and `0`.
  - Carrefour empty MinQty (RewardType 12).

### 5.2 DiscountedPrice vs ItemPrice: the rule

Method: each PromotionItem was joined to the same store's PriceFull `ItemPrice`. For Shufersal, a matched store-036 PromoFull was fetched to scratch, because the committed sample PromoFull is store 117. Three independent checks were run:
- **Description check.** "N ב-X" is parsed from `PromotionDescription`, and DP is compared with X (the bundle total) and X/N (the unit price) when N = MinQty.
- **DiscountRate check.** DiscountRate is compared with (1 − DP / (MinQty × ItemPrice)) × 100, the bundle reading, and with (1 − DP / ItemPrice) × 100, the per-unit reading.
- **Plausibility.** When MinQty > 1 and DP > ItemPrice, DP cannot be a per-unit price.

| Chain | Description check: DP == X (total) | DP == X/N (per unit) | DiscountRate matches bundle reading | Matches per-unit reading (MinQty > 1) |
|---|---|---|---|---|
| Shufersal 036 | 1,506 | 0 | 137 + 40 weighted (mq ≥ 1.5), plus 21 weighted at mq 0.2–0.3 | 0 |
| Rami Levy 001 | 3,178 | 0 | 2,993 | 1 ("השני בחצי") |
| Carrefour 002 | (descriptions carry no N ב-X) | – | 948 + 14 weighted | 0 |
| Yohananof 001 | 48 | 0 | 194 + 24 weighted + 34 weighted at mq 0.25–0.3 | 1 (weighted "טחון בקר טרי פרימיום 2ק ב110עד4ק": MinQty 1.90, DP 55.00 = per kg, rate 15 matches the per-kg reading) |
| Victory 009 | 1,878 | 0 | (laibcatalog DiscountRate uses another formula, below) | – |
| Mahsani 097 / 001 | 3,164 / 3,007 | 0 | (laibcatalog formula) | – |

**Rule, uniform across all six chains:**
1. **`DiscountedPrice` is the total price for `MinQty` units** (Schedule 3: "המחיר הכולל של המבצע"). The per-unit promo price is `DiscountedPrice / MinQty`.
   - Rami Levy "אוכמניות 2ב 24": MinQty 2, ItemPrice 14.90, DP 24.00, DiscountRate 19.46 = 1 − 24/29.80 → ₪12.00 per unit.
   - Carrefour "חומוס גדול 500 גרם" (club `2=…`): MinQty 3, ItemPrice 13.90, DP 12.00, DiscountRate 71.22 = 1 − 12/41.70. DP is below the single price and is still the 3-unit total.
   - Victory "2ב14.90 שמנת לבישול": MinQty 2, ItemPrice 8.90, DP 14.90.
   - Mahsani "מאפין אחווה … 10ב13": MinQty 10, ItemPrice 1.50, DP 13.
   - Yohananof "חצי באגט 4ב12.50": MinQty 4, ItemPrice 3.90, DP 12.50.
   - Shufersal "2ב18 קמח חיטה": MinQty 2, ItemPrice 13.90, DP 18.00.
2. **Weighted items with a real minimum weight** (MinQty 0.2–2.5 kg) follow the same rule.
   - Shufersal "ב- 2 ב 30 שח פילה אמנון": MinQty 1.50, DP 22.50 = 1.5 × 15.00/kg, DiscountRate 54 matches.
   - Yohananof "שוקיים מקוצר 2 קג ב60": MinQty 1.90, DP 57.00 = 1.9 × 30/kg.
   - Shufersal "200ב15 גאודה": MinQty 0.20, DP 15.00 = 0.2 × 75/kg.
   - One counter-example in the samples: Yohananof "טחון בקר טרי פרימיום 2ק ב110עד4ק" (MinQty 1.90, ItemPrice 64.90, DP 55.00), where DP is the per-kg price.
   - **Guard: flag, don't price.** If MinQty ≥ 0.1, MinQty ≠ 1, DP / MinQty < ItemPrice / 2, and DiscountRate matches the per-unit reading (1 − DP/ItemPrice) × 100 within 1 point, leave the row out of pricing. Across all six samples this matches exactly 2 rows: the Yohananof row above and Rami Levy "גולון טווינס השני בחצי". In the second, DP is the second unit's price, so neither reading gives a correct unit price.
3. **`MinQty = 0.01` (or `0.010`) is a sentinel for "any quantity"** on weighted items. There `DiscountedPrice` is already the per-kg / per-unit price, and DiscountRate matches the per-unit reading in every chain that uses it:
   - Rami Levy 56 items, e.g. "עוף שלם טרי מחפוד ב25.90": ItemPrice 27.90, DP 25.90.
   - Shufersal 206.
   - Carrefour 25.
   - Yohananof 48.

   Treat `MinQty < 0.1` as `MinQty = 1` for pricing.
4. **MinQty = 1** means DP is the unit promo price.
5. **Not usable as a shelf price.** Store these, but leave them out of `best_public_price` / `best_club_price` and basket math. The two structural rules come first; the keyword list is only an extra guard:
   - **`RewardType = 0`** ("בלא מבצע" in the spec) is never a price. Checked per chain: no RewardType 0 row carries a real bundle price. Its DP is either ItemPrice or ItemPrice repeated on an N+M or gift row:
     - Rami Levy "קנה 8 מארזי ארומה - קבל כוסות מתנה": MinQty 8, DP 21.90 = ItemPrice.
     - Shufersal "קופון ח"ע1+3 מחיות מטרנה", "ב. 2+1 נקניקיות".
     - Victory "2+1 שוקולד בייטס".
     - Mahsani "2+1 הזול מביניהם".
     - Yohananof "1+3 חינם הזול מביניהם".
   - **MinQty > 1 and DP == ItemPrice** is trusted only when the description's "N ב-X" confirms it (e.g. Rami Levy "מיונז 2ב17.80" ×8, Victory "2ב12.90" ×4, Mahsani ×4) or DiscountRate matches the bundle reading (e.g. Carrefour "מלפפון בחומץ" rate 50.00). Otherwise it is an N+M-free row. Yohananof also emits these with RewardType 10 ("1+3 חינם הזול מביניהם", 9 rows).
   - `DiscountedPrice = 0` (gift or coupon; DiscountRate 100).
   - Empty DP.
   - `AdditionalIsCoupon = 1`.
   - MinQty ≥ 100 (basket thresholds such as Rami 5990 and Carrefour 10000).
   - DP > MinQty × ItemPrice (e.g. Mahsani "שילוט להחלטה", Yohananof "מכשיר סודה סטרים" DP 279 vs ItemPrice 249, which are negative "discounts").
   - Promotions whose description says the cheaper or second item is discounted ("השני בחצי", "1+1", "2+1"). For these DP is either the second unit's price (Rami "גולון טווינס השני בחצי": MinQty 2, ItemPrice 17.90, DP 8.95) or equal to ItemPrice, which is what the guidance means by "no total price".
6. **DiscountRate is informative only.**
   - Current files use plain percent: Shufersal, Rami, Carrefour and Yohananof match (1 − DP/(MinQty × ItemPrice)) × 100 to within 1 point.
   - Victory and Mahsani (the same laibcatalog software) use a formula that matches neither reading for MinQty > 1. Example: "2ב14.90 שמנת" has rate 8.87 = 2.90 / (14.90 + 17.80).
   - The legacy Yohananof file uses true hundredths of a percent (`10000`).
   - Never derive a price from it.
7. **Promotion items not in the store's PriceFull** are common. Promotions list chain-wide item sets: Rami Levy 3,305 of 9,189 codes, Carrefour 4,549 of 6,606. Skip promotion items with no current price row in that store.

### 5.3 Other promo observations
- Mahsani store 097 is an online store. Its promotions carry "*אונליין" prefixes and "משלוח חינם אונליין" (delivery fee) lines. Mahsani promotions also include "הצגת תעודת זהות" items with DP = ItemPrice.
- Validity windows can be very long: Shufersal 2014-07-16 → 2031-01-01, Mahsani → 2028-01-01. Use them as given.
- `MinNoOfItemOffered` is `10` everywhere. `PromotionDays` and `RedemptionLimit` are mostly empty.
- `AllowMultipleDiscounts`: Shufersal and Yohananof `1` on every promotion; Rami Levy, Carrefour, Victory and Mahsani `0` on every promotion.

## 6. Mahsani Ashuk: why the scraper downloaded nothing

- **Library code** (`il_supermarket_scarper/scrappers/victory.py`, `_LaibcatalogApiScraper.get_request_url`): for each chain id it calls `GET https://laibcatalog.co.il/webapi/api/getbranches?edi=<id>` and **skips the chain when the branch list is empty**. The comment says getfiles without a valid root returns HTTP 400.
- **Live site, getbranches probed four times on 2026-11-29:**
  - `getbranches?edi=7290661400001` → `200 []`, every time.
  - `getfiles?edi=7290661400001` → 1,442 entries: price 1,220, pricefull 74, promofull 74, promo 72, stores 2, covering 72 branch numbers that match the 72 StoreIDs in the Stores file exactly.
  - `getbranches?edi=7290633800006` → `[]`, and `getfiles?edi=7290633800006` → `400 {"message":"FilesRootPath is invalid"}`. That second chain id has no files.
  - Victory's `getbranches?edi=7290696200003` returns its branch list, which is why Victory works.
- **The portal page itself** (`https://laibcatalog.co.il/mshuk/index.html`) hard-codes `DEFAULT_EDI = "7290661400001"`. It uses getbranches only to label rows, and it downloads from `https://laibcatalog.co.il/webapi/7290661400001/<fileName>`, the same URL shape the library builds.
- **Conclusion:** the library's empty-branches guard is wrong for Mahsani. The fix is to call `getfiles` anyway and skip only on HTTP 400 / `FilesRootPath is invalid` (request to the scraper owner in the report).
- **Fetched** with a script outside the repo (httpx, gzip-decoded). All files are gzip, UTF-8, `<Root>`:
  - `Stores7290661400001-000-20261129060100-060100.xml`: 72 stores.
  - `PriceFull7290661400001-001-001-20261129-042042.xml` + `PromoFull7290661400001-001-001-20261129-042058.xml`: **store 001 "ב"ש-בית אשל", physical. Use this pair for fixtures.**
  - `PriceFull7290661400001-003-097-20261129-050358.xml` + `PromoFull7290661400001-003-097-20261129-050409.xml`: store 097 "אינטרנט", StoreType 2 (online). Useful as the online-channel fixture.
