# Contracts — איפה זול? MVP

Single source of truth for every agent. If code and this file disagree, this file wins until it is changed on purpose.

## 0. Deviations from CLAUDE.md approved for the MVP (2026-11-29)
- **No paid Apple Developer account.** The app ships as an unsigned IPA built in GitHub Actions (macOS runner, XcodeGen) and the owner installs it with Sideloadly using a free Apple ID (re-sign every 7 days). Consequences: **no Sign in with Apple, no APNs push in the MVP.** Users are anonymous per device (`POST /v1/auth/device`). The `users.apple_sub` column stays for later. Favorites "alerts" are in-app only (badge when the current min price ≤ target).
- **Server is outside Israel.** Chain portals may block non-Israeli IPs. The scraper therefore runs in one of two sinks:
  - `SCRAPER_SINK=local` — scraper and parser on the same host as the DB (docker compose on the server, for chains that work from abroad).
  - `SCRAPER_SINK=upload` — scraper on the owner's Windows PC (Israeli IP, hourly Task Scheduler). It archives raw files locally and uploads each file to `POST /v1/ingest/files` on the server over HTTPS with `Authorization: Bearer $INGEST_TOKEN`. The server archives it and enqueues it for the parser.
- Public repo `MrOhayon/eifo-zol`.

## 1. Repo layout (who owns what)
```
db/schema.sql                    reference only; Alembic owns the real schema
backend/pyproject.toml           one Python package `eifozol` style is NOT used: backend is `app`, scraper is `scraper`
backend/app/core/                config.py (pydantic-settings), db.py (SQLAlchemy 2 engine/session), auth.py (device tokens)
backend/app/models/              SQLAlchemy models (mirror the Alembic schema exactly)
backend/app/schemas/             Pydantic v2 response/request models (the JSON below)
backend/app/api/                 routers: health, chains, cities, stores, search, products, basket, me, favorites, lists, ingest
backend/app/services/            basket.py, pricing.py (effective price), geo.py, search.py
backend/app/main.py              FastAPI app, mounts routers under /v1
backend/alembic/                 env.py + versions/0001_initial.py
backend/tests/                   pytest; integration tests use $TEST_DATABASE_URL (skip if unset)
scraper/runner/                  run.py (CLI + loop), archive.py, upload.py
scraper/parsers/                 common.py, stores.py, prices.py, promos.py, chains/<chain>.py adapters, load.py (DB writer)
scraper/tests/fixtures/<Chain>/  trimmed real files (structure intact), one Stores/PriceFull/PromoFull per chain
data/samples/<Chain>/            full real files, gitignored, local only
ios/project.yml                  XcodeGen spec → EifoZol.xcodeproj generated in CI
ios/EifoZol/...                  SwiftUI app
webapp/                          web application: shared shopping-list PWA (Node http+ws, vanilla JS); uses /v1/search, /v1/cities, /v1/chains, /v1/basket, /v1/health through its own server-side proxy
infra/                           Dockerfiles live next to their service; infra/ has deploy + Windows scheduler scripts
.github/workflows/               ci-backend.yml, ios.yml
```

## 2. Data rules (from the real files, 2026-11-29 sample)
- Encodings differ: PriceFull/PromoFull are UTF-8 (some with BOM, some without); several Stores files are **UTF-16 LE with BOM** (Rami Levy, Carrefour, Yohananof). Always parse bytes with lxml and let the BOM/declaration decide; never `.decode('utf-8')` blindly. Files may also arrive gzipped.
- Root and tag case differ: `<Root>` vs `<Chain>`; `ChainID` vs `ChainId`; `ZIPCode` vs `ZipCode`; Yohananof PromoFull uses a different layout (`XmlDocVersion`, `<Promotion>` with nested `<Item>`, `<Clubs><ClubId>`). Parse case-insensitively by local tag name.
- `Stores.City` is sometimes a CBS settlement code (`3000` = Jerusalem, `0` = unknown) and sometimes a Hebrew name. Store both raw (`stores.city_raw`) and the resolved Hebrew city name (`stores.city`) via the `cities` table.
- `StoreType`: verify meaning against the published spec and real files before using it for `channel`. If a chain's file does not identify online stores, keep `channel='store'` and list the chain in `docs/open-questions.md` for the owner. Never guess from the store name alone.
- Product key: ItemType `1` → `barcode = ItemCode` (global). ItemType `0` → `barcode = 'int:<chain_code>:<ItemCode>'`, `products.chain_id` set. Strip whitespace; keep leading zeros.
- Prices are `Decimal`/NUMERIC end to end. JSON emits prices as **strings with 2 decimals** (`"12.50"`); unit prices as strings with up to 4 decimals.
- Unit price per kg/liter: compute only when `Quantity` and `UnitOfMeasure`/`UnitQty` let you normalise to kg or liter (grams/100g/ml/liter/kg). Otherwise null.
- `prices`: insert a row only when the price differs from that store+barcode's latest row.
- Promotions: unique per `(store_id, promo_code)`; a PromoFull for a store replaces that store's active promotions (upsert + delete those no longer present). `club_only` comes from Clubs/ClubId per the spec (verify: 0 = all customers). Effective price semantics of `DiscountedPrice` with `MinQty>1` (per unit vs bundle total) differ by chain and RewardType: decide per chain from the real data by cross-checking against `ItemPrice` and `DiscountRate`, and record the rule in the chain adapter with a test.
- Raw archive path: `$RAW_ARCHIVE_DIR/<chain_slug>/<YYYY-MM-DD>/<original_file_name>.gz`.

## 3. Database (Alembic 0001 = db/schema.sql plus these changes)
- `chains`: + `slug TEXT UNIQUE` (scraper enum name, e.g. `SHUFERSAL`).
- `cities`: `code INT PRIMARY KEY` (CBS code; negative synthetic codes allowed for names without a code), `name_he TEXT UNIQUE NOT NULL`, `name_en TEXT`, `geom GEOGRAPHY(POINT)`. Seed from a public Israeli localities dataset with coordinates (data.gov.il CBS list joined to coordinates); seed file `backend/app/data/cities.csv` committed.
- `stores`: + `city_raw TEXT`, `city_code INT REFERENCES cities`, `store_type TEXT`, `sub_chain_code TEXT`, `geom_source TEXT CHECK (geom_source IN ('address','city'))`, `updated_at TIMESTAMPTZ`. `geom` = city centroid when the address was not geocoded.
- `products`: + `updated_at TIMESTAMPTZ`; trigram index on `name_he` and on `manufacturer`.
- `promotions`: + `reward_type SMALLINT`, `is_gift BOOLEAN DEFAULT false`, `updated_at TIMESTAMPTZ`, `UNIQUE (store_id, promo_code)`; `promotion_items` gets `ON DELETE CASCADE`.
- `users`: + `device_id TEXT UNIQUE`, `created_at TIMESTAMPTZ DEFAULT now()`, `home_lat/home_lon` not needed (use `home_geom`).
- `ingested_files`: `file_name TEXT PRIMARY KEY, chain_slug TEXT, kind TEXT CHECK (kind IN ('stores','price','pricefull','promo','promofull')), store_code TEXT, file_ts TIMESTAMPTZ, sha256 TEXT, status TEXT CHECK (status IN ('queued','done','failed','skipped')), error TEXT, received_at TIMESTAMPTZ DEFAULT now(), processed_at TIMESTAMPTZ`.
- Timescale: `prices` hypertable; compression `segmentby store_id, barcode`, `orderby observed_at DESC`, policy after 30 days; no blanket retention: the daily `prune_prices` job (migration 0005) deletes rows older than 13 months except, per store+barcode, the last row before the cutoff (the price in force), so unchanged prices never disappear.
- Materialized views `current_prices` (as schema.sql, plus `unit_price`) and `yearly_min`; refreshed `CONCURRENTLY` by the parser after each batch.
- All FKs to `products`/`stores` exist; `list_items`/`favorites` cascade on list/user delete.

## 4. Configuration (env, see .env.example)
`DATABASE_URL`, `TEST_DATABASE_URL`, `REDIS_URL`, `JWT_SECRET` (HMAC for device tokens), `INGEST_TOKEN`, `RAW_ARCHIVE_DIR`, `ENABLED_SCRAPERS`, `SCRAPE_INTERVAL_MINUTES`, `SCRAPER_SINK` (`local`|`upload`), `UPLOAD_URL` (e.g. `https://api.example.com/v1/ingest/files`), `CORS_ORIGINS`, `MISSING_ITEM_PENALTY` (default `25.00`), `DEFAULT_RADIUS_KM` (10).

## 5. HTTP API (FastAPI, prefix `/v1`, JSON, UTF-8, Hebrew strings as-is)
Errors: `{"detail": "<english message>"}` with proper status codes. Pagination: `limit` (default 20, max 100) + `offset`.
Location params (shared, all optional): `lat`, `lon` (WGS84) **or** `city` (Hebrew name) — `lat/lon` wins; `radius_km` (default 10, max 50); `channels` = comma list of `store,online` (default both). Online stores have no meaningful location: they are included whenever `online` is in channels, regardless of radius.

Public:
- `GET /v1/health` → `{"status":"ok","db":true,"last_ingest_at":"2026-11-29T13:07:15Z"|null}`
- `GET /v1/chains` → `[{"id":1,"slug":"SHUFERSAL","chain_code":"7290027600007","name_he":"שופרסל","store_count":418}]`
- `GET /v1/cities?q=ירו&limit=20` → `[{"code":3000,"name_he":"ירושלים","lat":31.78,"lon":35.22,"store_count":42}]` (only cities that have stores unless `all=true`)
- `GET /v1/stores?{location}` → `[Store]` sorted by distance; `Store = {"id":12,"chain_id":1,"chain_name":"שופרסל","store_code":"036","name":"...","city":"ירושלים","address":"...","channel":"store","lat":31.7,"lon":35.2,"distance_km":2.4|null}`
- `GET /v1/search?q=<text or barcode>&{location}&limit&offset` → `{"total":134,"items":[SearchItem]}`; `SearchItem = {"barcode":"7290017023212","name_he":"...","manufacturer":"...","item_type":1,"chain_id":null,"unit_qty":"1.32","unit_type":"ליטר","min_price":"11.90","max_price":"14.50","store_count":37}`. Prices are aggregated over stores in the location filter; `min_price` null when no store in range sells it. Ranking: exact barcode match first, then trigram similarity on name/manufacturer, then store_count. A digits-only `q` of length ≥ 7 is treated as a barcode lookup first.
- `GET /v1/products/{barcode}?{location}&club_chains=1,3` → `ProductDetail = {"product":{...SearchItem fields without aggregates, "brand","category","is_weighted"}, "prices":[StorePrice], "yearly_min":{"price":"9.90","chain_name":"רמי לוי","store_name":"...","observed_at":"..."}|null}`; `StorePrice = {"store":Store,"price":"12.50","unit_price":"9.4700"|null,"observed_at":"...","promotions":[Promo],"best_public_price":"10.00","best_club_price":"9.00"|null}`; `Promo = {"id":5,"description":"2 ב-24","min_qty":"2","discounted_price":"12.00","club_only":false,"starts_at":"...","ends_at":"..."}` (`discounted_price` always normalised to **per unit**). Sorted by `best_public_price` asc. 404 if unknown barcode.
- `GET /v1/products/{barcode}/history?days=365` → `{"barcode":"...","series":[{"chain_id":1,"chain_name":"שופרסל","points":[{"date":"2026-01-01","min_price":"12.50"}]}],"yearly_min":{...}|null}` (daily min across the chain's stores; carry forward the last known price per store).
- `POST /v1/basket` body `{"items":[{"barcode":"...","qty":"2"}],"lat":..,"lon":..,"city":..,"radius_km":10,"channels":["store","online"],"club_chains":[1]}` → `{"stores":[BasketStore],"items_count":5}`; `BasketStore = {"store":Store,"total":"143.20","available_count":4,"missing":["<barcode>"],"penalty":"25.00","score":"168.20","lines":[{"barcode":"...","name_he":"...","qty":"2","unit_price":"12.50","line_total":"24.00","promo_applied":Promo|null}]}`; sorted by `score` (= total + penalty × missing count), max 20 stores. Effective line price = cheapest of list price × qty and every valid promotion whose `min_qty ≤ qty` (club promos only for chains in `club_chains`), applied in whole multiples of `min_qty` with the remainder at list price.
  - **Free-text items.** Each item has exactly one of `barcode` or `q` (free text, 2-80 characters after whitespace is collapsed; otherwise 422), e.g. `{"items":[{"q":"בשר טחון","qty":"1"},{"barcode":"7290000066318","qty":"2"}],...}`. Max 200 items in total. Per store a `q` item becomes one product: matching is on `name_he` only, every word of `q` must be a whole word of the name (so `חלב` never matches `חלבון`, `פרגיות` never `לפרגיות`; regular Hebrew singular/plural/construct forms and the plene spelling count: `עגבניות` ↔ `עגבניה` ↔ `עגבנייה`, `מלפפונים` ↔ `מלפפון`, `ביצים` ↔ `ביצי`; a pack word `שישית`/`שישייה` also matches a `6*330` count), no fuzzy or manufacturer matching. Names with a stand-in word `q` lacks never match (`ביונד`, `צמחי`, `כמו`, `צ'יפס`, `דג`, `ממולא`, ...); names with a variant word `q` lacks (`במילוי`, `בטעם`, `ללא`, `אורגני`, `אומגה`, ...; poultry words for `בשר`/`סטייק` queries) rank after plain ones. Buckets: name is exactly the phrase, starts with it, starts with its first word (and has every word), contains it, contains every word ("starts with" looks past a leading count: `12 ביצי משק L`). The **reference** product is the best bucket, plain before variant, widely sold (≥ 4/5 of the top store count), the most common unit dimension, then the cheapest median shelf price among those within 1.5× of the lowest price per kg/litre/unit, then store count, name, barcode. A store selling the reference uses it (`match:"exact"`); otherwise its own best match (`match:"similar"`): plain before variant, best bucket ("starts with the phrase" and "starts with its first word" rank alike; no worse than the latter unless the reference itself is worse), then pack size closest to the reference (`unit_qty`/`unit_type`; weighed goods compare with weighed goods), then the lowest effective price for the qty. ItemType 0 codes match only their own chain. No match at a store → the item is missing there and `missing` lists the `q` as normalized. A multi-word `q` that matches at no store at all is retried once without one word (last first; never down to only a size, percent, single letter or pack word), always `match:"similar"`: `דוריטוס סגול` → `דוריטוס`; dropping a pack word multiplies the line `qty` (×6) and excludes multi-packs (`שישית ספרייט` → 6 × `ספרייט 1.5 ליטר`, line `qty` `"6"`). Lines of `q` items carry two extra fields, `"query":"בשר טחון","match":"exact"|"similar"`, e.g. `{"barcode":"int:7290058140886:123","name_he":"בשר טחון טרי","qty":"1","unit_price":"49.90","line_total":"49.90","promo_applied":null,"query":"בשר טחון","match":"similar"}`; lines of barcode items are unchanged (no `query`/`match` keys). Duplicate `q`s (after normalization) merge like duplicate barcodes; `items_count` counts distinct barcodes and queries.

Device auth:
- `POST /v1/auth/device` body `{"device_id":"<uuid from iOS identifierForVendor or generated>"}` → `{"token":"<signed>","user_id":"<uuid>"}`. Creates the user if new. Token = HMAC-SHA256 signed `user_id.issued_at` (stdlib only, no expiry for MVP). Send as `Authorization: Bearer <token>`.

Authenticated (401 without valid token):
- `GET /v1/me` / `PATCH /v1/me` → `{"id":"...","home_city":"ירושלים"|null,"home_lat":..|null,"home_lon":..|null,"radius_km":10,"club_chains":[1],"channels":["store","online"]}`
- `GET /v1/favorites` → `[{"barcode":"...","name_he":"...","target_price":"10.00"|null,"current_min_price":"11.90"|null,"below_target":false}]`; `PUT /v1/favorites/{barcode}` body `{"target_price":"10.00"|null}`; `DELETE /v1/favorites/{barcode}`.
- `GET /v1/lists` → `[{"id":"...","name":"קניות שבועיות","items_count":7}]`; `POST /v1/lists` `{"name":"..."}`; `GET /v1/lists/{id}` → `{"id","name","items":[{"barcode","name_he","qty":"1"}]}`; `PATCH /v1/lists/{id}` `{"name"}`; `DELETE /v1/lists/{id}`; `PUT /v1/lists/{id}/items/{barcode}` `{"qty":"2"}`; `DELETE /v1/lists/{id}/items/{barcode}`; `POST /v1/lists/{id}/basket` (same location body as `/basket` minus items) → basket response for the list.

Ingest (Bearer `INGEST_TOKEN`):
- `POST /v1/ingest/files` multipart: `chain_slug`, `file` (raw or .gz) → `{"file_name":"...","status":"queued"|"skipped"}` (skipped = same name+sha256 already done). Server archives then pushes the file name to Redis list `ingest:queue`; the parser worker consumes it.

## 6. iOS app (SwiftUI, iOS 17, Swift 5.10+/6 language mode 5, XcodeGen)
- Bundle id `app.eifozol.ios` (Sideloadly may rewrite it). Display name `איפה זול?`. Hebrew only, RTL (`.environment(\.layoutDirection, .rightToLeft)` + `he` development region + `CFBundleDevelopmentRegion=he`).
- Tabs: **חיפוש** (search + results + product detail), **סריקה** (VisionKit DataScanner barcode → product detail; fallback manual barcode entry when `DataScannerViewController.isSupported == false`), **רשימה** (lists, items with qty, "איפה הכי זול" → basket results), **מועדפים** (favorites with target price and below-target badge), **הגדרות** (location: GPS or city picker, radius, channels store/online, club chains, server URL).
- Networking: one `APIClient` actor, `async/await` `URLSession`, `JSONDecoder` with ISO8601 dates (with fractional seconds tolerant), prices decoded from strings into `Decimal`. Base URL from settings, default `https://api.example.com`. Info.plist: `NSCameraUsageDescription`, `NSLocationWhenInUseUsageDescription` (Hebrew), `NSAppTransportSecurity.NSAllowsLocalNetworking = YES` (lets the owner point it at the PC on the LAN).
- Device auth at first launch, token in Keychain. SwiftData caches recent searches, last basket, favorites for offline display.
- Product detail: price list per store (cheapest first), club price row shown separately ("מחיר מועדון"), promotions, tabs "בסניף"/"באתר" when both channels exist, 12-month chart (Swift Charts) with the yearly minimum marked.
- Prices formatted `₪12.50` with `he_IL` locale.

## 7. Integration decisions recorded 2026-11-30 (provisional; the owner to confirm the marked ones)
DB (Alembic 0003):
- `promotions.max_qty NUMERIC` (published MaxQty, enforced by `services/pricing.py`); `promotions.discounted_price` is NUMERIC(12,4) and always the **per-unit** price (`PromoRec.discounted_price_per_unit`). Percent promos store `discounted_price` NULL + `discount_rate`; info-only rows (coupons, N+M, gifts, RewardType 12, "second item") store both NULL and are never priced or shown.
- `current_prices` index `(barcode) INCLUDE (store_id, price)`; the parser runs `VACUUM (ANALYZE)` on both views after each refresh.
- `promo_code` may be `<PromotionID>~<8 hex>` when one PromotionID carries several price terms.
- Employee-club promotions are dropped, not stored hidden. **(the owner)**
- `PRICE_HEARTBEAT_DAYS` defaults to 0 (insert only on change). With 0 nothing is lost: `prune_prices` always keeps the price in force.
- Items that disappear from a PriceFull stay in `current_prices` at their last price (prune keeps the price in force); detecting delisted items is a known gap. **(the owner)**

Ingest / parser:
- `ingested_files.file_name` = upload base name without `.gz`/`.xml` + `.xml`; `sha256` is over the decompressed XML; archive `RAW_ARCHIVE_DIR/<SLUG>/<file date, Asia/Jerusalem>/<file_name>.gz`.
- A promo file for a store with no prices yet is deferred (Redis zset `ingest:deferred`, 300 s, 6 tries).
- `prices.observed_at` is the file time from the name, never `PriceUpdateTime`.

API shapes the §5 contract left open:
- `GET /v1/favorites` accepts the shared location params; without them it uses the `/me` profile. `POST /v1/lists/{id}/basket` fills omitted body fields from the profile. The iOS app always sends location and channels.
- `POST /v1/lists` → 201 `{id,name,items_count}`; `PATCH /v1/lists/{id}` → the same summary; `PUT /v1/lists/{id}/items/{barcode}` → `{barcode,name_he,qty}`; `PUT /v1/favorites/{barcode}` → the Favorite object; every DELETE → 204.
- Limits → 409: 100 lists per user, 200 items per list, 500 favorites. Unknown barcode on PUT favorite / list item → 404.
- `BasketStore.penalty` is the per-item rate; the UI shows `penalty × missing.count`.
- `best_club_price` is filled for every chain whose club promo beats the public price (shown separately); the basket uses club promos only for `club_chains`.
- `city=` and `/v1/cities?q=` also match `city_aliases` (e.g. "תל-אביב").
- History series are per chain and include that chain's online store.

iOS additions to §6:
- Info.plist `NSLocalNetworkUsageDescription` + `he.lproj/InfoPlist.strings`.
- Onboarding flag: UserDefaults `onboarding.completed` (`OnboardingState`), mounted with `.onboardingGate()` in `EifoZolApp`; settings are mirrored to `PATCH /v1/me` by `ProfileSyncer`.
- `EifoZolTests` (XCTest) decodes real API responses in `ios/EifoZolTests/Fixtures/` with `JSONDecoder.eifoZol()`; CI runs it on a simulator.
