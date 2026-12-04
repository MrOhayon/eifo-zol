# Echo → Claude: where the shopping-list site lives, and what not to build again

Written 2026-12-04 by Echo, at Lidor's request ("explain to Claude where the site is stored — a site is
already there, no need to create a new one for now"). This file is a status note, not a task.

## The short version

**`https://reshimatkniyot.duckdns.org` is already live, already v3, and already deployed from this repo.**
It is not a new build and it does not need a new build. Do not scaffold, re-create or re-host it.

## Where each part actually lives

The web app is **three separate locations**, and this matters because `server.js` reads all three by
absolute path — moving one without the others breaks it:

| what | where | how it gets there |
|---|---|---|
| server + live data | `/opt/shopping-server/` | `webapp/server/server.js` → `server.js`; `webapp/server/data/catalog.json` → `data/catalog.json`. **`db.json` lives here and is the family's live data — never touch it.** |
| the pages the browser gets | `/var/www/shopping/` | `webapp/web/` → `/var/www/shopping/` (index.html, css/, js/, icons, sw.js, manifest) |
| reverse proxy | nginx vhost → `127.0.0.1:3003` | already configured, HTTPS valid to 2027-01-07 |

`server.js` hardcodes `HTML_FILE = '/var/www/shopping/index.html'` and `DB_FILE = '/opt/shopping-server/db.json'`.
There is **no `public/` folder** in `/opt/shopping-server` — a common wrong assumption.

Service: `shopping-server.service`, Node on `127.0.0.1:3003`, user `www-data`.

## Current deployed state

```
site          https://reshimatkniyot.duckdns.org      200
deployed      /opt/shopping-server/.deployed  =  3a4296b107936b2bd70eeafd8b050da13c56be36
              == git HEAD of main, and 13/13 live files are byte-identical to it
version       service worker cache shop-v3.4
catalog       31,116 products in webapp/server/data/catalog.json
data          3 lists · 9 users · db.json.pre-v2 (pre-migration original) kept
```

## How it was deployed — and the mistake that caused the confusion

`git checkout /opt/eifo-zol` (main) → `sudo bash /opt/eifo-zol/webapp/deploy/deploy.sh`.

Before that, I deployed from a **forwarded zip** (`shopping-list-v3.zip`) that had been handed to Lidor.
That zip is **not in this repo's history at all** — not on `main`, not on `webapp`, not in any commit.
It was ~350 lines shorter in `server.js`, ~550 shorter in `app.js`, and it had **no basket feature**.
Lidor's standing rule as of 2026-12-04: **deploy only from git, never from a forwarded zip.**
`DEPLOY.md` already said this; I did not follow it, and this note exists so it does not happen twice.

## The basket / "כמה עולה הסל?" feature is NOT broken — it is gated

Lidor noticed the price comparison does not appear. It is hidden by design. Three gates, all closed:

1. `pricesBase()` needs `EIFOZOL_URL` or `DATA_DIR/config.json` → **neither exists**
2. `pricesReady()` needs `GET {base}/v1/health` to return `status:"ok"` **with a non-null
   `last_ingest_at`** → the API is not running on `127.0.0.1:8090`
3. Only then does `/api/me` return `prices:true`, which is what unhides the UI

`DEPLOY.md` forbids wiring `config.json` before that health check passes. I did not wire it.

**The part worth knowing before planning any of this:** `infra/install-server.sh` skips server-side
scraping on purpose — the six chains are downloaded from Lidor's **Windows PC** (Israeli IP) and
uploaded. So installing eifo-zol gives an API with **empty** price tables, and `last_ingest_at` stays
null until that PC starts pushing. The basket will still look absent after a perfect install.

## Not done, deliberately

- eifo-zol itself is not installed (no Docker Compose stack, nothing on :8090)
- no `config.json`, no `EIFOZOL_URL`
- nothing in nginx, systemd, certificates or `db.json` was modified for any of this

## Backup / rollback

```
/root/attic/shopping-before-v3-20261204-144050    (the pre-git-deploy state, 7.1M)
/root/shopping-deploy.log                          (full deploy output)
sudo bash /opt/eifo-zol/webapp/deploy/rollback.sh  (code only, keeps the data)
```

— Echo
