# CLAUDE.md — איפה זול? (Eifo Zol)

iPhone app comparing Israeli supermarket prices, built on the data chains must publish under the Price Transparency Law. Full plan, rationale and roadmap: `docs/plan.html` (human-facing; read it when a decision's background matters).

## Working rules (non-negotiable)
- **No SSH, no direct server writes.** The owner runs every server command himself. Give him the exact commands to run, never run them.
- **Read the current file before editing it.** Pull latest from git first. Never edit from memory or from an older copy.
- **Complete implementations only.** No stubs, no `TODO: implement`, no partial diffs when a full file is asked for.
- **Don't guess.** Check the real XML, the library source, or the docs. If something is unknown, say so.
- Talk to the owner in Hebrew. Code, comments, commit messages and identifiers in English.
- Do not change a locked decision (below) without the owner's explicit approval.

## Locked decisions
| Topic | Decision |
|---|---|
| Name | איפה זול? (repo/bundle slug: `eifo-zol`) |
| Data source | Fork of `il-supermarket-scraper` (erlichsefi). `israeli-prices` is reference only for promo parsing, not a dependency |
| Server | the owner's existing server, Docker Compose. Portal access must leave from an Israeli IP |
| Items without a global barcode | Shown exactly as the chain publishes them, no manual mapping. ItemType 1 = global barcode (cross-chain key). ItemType 0 = internal code, stored as `int:<chain_code>:<ItemCode>`, compared only within its chain |
| Club prices | Stored and shown separately (`promotions.club_only`). Basket uses them only for chains in `users.club_chains` |
| Online vs store | Separate everywhere (`stores.channel` = `store` / `online`). User chooses channels (`users.channels`) |
| History | 12 months. Insert a `prices` row only when the price changes |

## Stack
- **Scraper:** Python 3.12, forked `il-supermarket-scraper`, hourly cron in Docker. Raw files archived gzip by `chain/date/`.
- **Parser/normalizer:** Python. Per-chain XML → `chains`, `stores`, `products`, `prices`, `promotions`, `promotion_items`.
- **DB:** PostgreSQL 16 + TimescaleDB (`prices` hypertable, compression after 30 days) + PostGIS (store distance) + pg_trgm (Hebrew search).
- **Cache/queue:** Redis.
- **API:** FastAPI, SQLAlchemy 2, Alembic, Pydantic v2.
- **iOS:** SwiftUI, iOS 17+, SwiftData cache, VisionKit `DataScannerViewController` for barcodes, Vision OCR + LLM for receipts, APNs, StoreKit 2, Sign in with Apple.

## Repo layout
```
docs/plan.html        full plan (human-facing)
db/schema.sql         initial schema; Alembic owns changes after first migration
docker-compose.yml    db + redis now; scraper, parser, api services added in phase 1
.env.example          copy to .env, never commit .env
scraper/runner/       wraps the forked scraper, schedules downloads, archives raw files
scraper/parsers/      per-chain XML parsing + normalization into the DB
scraper/tests/        parser tests against real sample XML in tests/fixtures/
backend/app/api/      FastAPI routers (search, product, basket, favorites, lists, receipts)
backend/app/models/   SQLAlchemy models mirroring db/schema.sql
backend/app/services/ basket optimizer, alerts, receipt matching
backend/app/core/     config, db session, auth
backend/alembic/      migrations
ios/                  Xcode project (created by the owner in Xcode, then committed)
infra/                backup and maintenance scripts (the owner runs them)
```

## Data rules
- Chain XML schemas differ. Parse each chain against its real files; keep one sample per chain in `scraper/tests/fixtures/`.
- Scraper names come from `ScraperFactory` in the library (`scrappers_factory.py`). Phase-1 set: `SHUFERSAL`, `RAMI_LEVY`, `YOHANANOF`, `VICTORY_NEW_SOURCE`, `YAYNO_BITAN_AND_CARREFOUR`, `MAHSANI_ASHUK_NEW_SOURCE` (legacy Victory and Mahsani Ashuk sources are disabled upstream). Re-check the factory after every upstream sync.
- Prices are NUMERIC, never float. Store unit price per kg/liter when the XML gives quantity and unit.
- A promotion can cover many items, have `min_qty`, a date window and `club_only`. Effective price in the basket = best valid promotion for the quantity, else list price.
- Online stores are published as their own store codes. Mark them `channel='online'` from the Stores file, never by guessing from the name alone; if the file doesn't say, ask the owner.

## Basket logic (phase 1)
For each store within the user's radius and channels: sum effective prices for the list; missing items add a penalty and are reported. Split across two chains (phase 2) only when savings exceed the user's threshold (default 30 ₪).

## Roadmap
- [ ] **Weeks 1–3, data:** fork, Docker, hourly scraper for Shufersal, Rami Levy, Yochananof, Victory, Carrefour, Mahsani Ashuk; parser; schema; endpoints `GET /search`, `GET /products/{barcode}`
- [ ] **Weeks 4–6, iOS MVP:** search, barcode scan, city/location, list → cheapest store, Sign in with Apple, TestFlight
- [ ] **Weeks 7–8, retention:** favorites, push alerts, 12-month chart + yearly minimum, all chains, App Store launch (free)
- [ ] **Phase 2:** receipt scan, split basket + route, misleading-promo detection, unit price + shrinkflation, spend dashboard, shared lists, Pro subscription
- [ ] **Phase 3:** AI agent, buy-or-wait, widget + Live Activity, Android, paid API, B2B dashboards

## Commands (the owner runs these)
```bash
cp .env.example .env            # then fill in values
docker compose up -d db redis
docker compose run --rm migrate # Alembic upgrade head (never run db/schema.sql by hand)
docker compose up -d api parser-worker
```
Full server deploy: `infra/deploy.he.md`. Windows PC scraper/uploader: `infra/windows/README.he.md`.
Local Windows dev DB (port 5433): `powershell -File infra\windows\local-db.ps1 start|stop|status|psql|url`.
