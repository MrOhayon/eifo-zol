"""Initial schema: db/schema.sql plus the docs/contracts.md section 3 changes.

Revision ID: 0001
Revises:
Create Date: 2026-11-29

Explicit SQL on purpose: TimescaleDB (hypertable, compression, retention), PostGIS geography
and the materialized views have no portable Alembic operations. Constraint and index names
are spelled out so the SQLAlchemy models in app/models can mirror them exactly.

Extensions are created here but not dropped on downgrade: they are database-level objects
that may be shared with other schemas (and on the dev box were installed by the DB setup).
"""

from __future__ import annotations

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


EXTENSIONS = """
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
"""

REFERENCE_TABLES = """
CREATE TABLE chains (
    id          SERIAL,
    chain_code  TEXT,
    slug        TEXT,
    name_he     TEXT,
    logo_url    TEXT,
    CONSTRAINT chains_pkey PRIMARY KEY (id),
    CONSTRAINT chains_chain_code_key UNIQUE (chain_code),
    CONSTRAINT chains_slug_key UNIQUE (slug)
);
COMMENT ON COLUMN chains.slug IS 'il-supermarket-scraper enum name, e.g. SHUFERSAL';

CREATE TABLE cities (
    code     INTEGER NOT NULL,
    name_he  TEXT NOT NULL,
    name_en  TEXT,
    geom     geography(POINT, 4326),
    CONSTRAINT cities_pkey PRIMARY KEY (code),
    CONSTRAINT cities_name_he_key UNIQUE (name_he)
);
COMMENT ON COLUMN cities.code IS 'CBS locality code; negative synthetic codes for names without one';
CREATE INDEX ix_cities_geom ON cities USING gist (geom);
CREATE INDEX ix_cities_name_he_trgm ON cities USING gin (name_he gin_trgm_ops);

-- channel: 'store' = physical branch, 'online' = the chain's delivery site (own store code)
CREATE TABLE stores (
    id              SERIAL,
    chain_id        INTEGER NOT NULL,
    store_code      TEXT NOT NULL,
    channel         TEXT NOT NULL DEFAULT 'store',
    name            TEXT,
    city            TEXT,
    city_raw        TEXT,
    city_code       INTEGER,
    address         TEXT,
    store_type      TEXT,
    sub_chain_code  TEXT,
    geom            geography(POINT, 4326),
    geom_source     TEXT,
    updated_at      TIMESTAMPTZ,
    CONSTRAINT stores_pkey PRIMARY KEY (id),
    CONSTRAINT stores_chain_id_store_code_key UNIQUE (chain_id, store_code),
    CONSTRAINT stores_chain_id_fkey FOREIGN KEY (chain_id) REFERENCES chains (id),
    CONSTRAINT stores_city_code_fkey FOREIGN KEY (city_code) REFERENCES cities (code),
    CONSTRAINT stores_channel_check CHECK (channel IN ('store', 'online')),
    CONSTRAINT stores_geom_source_check CHECK (geom_source IN ('address', 'city'))
);
COMMENT ON COLUMN stores.city IS 'Resolved Hebrew city name (cities.name_he)';
COMMENT ON COLUMN stores.city_raw IS 'City value exactly as the Stores file sent it';
COMMENT ON COLUMN stores.geom IS 'City centroid when the address was not geocoded (geom_source=city)';
CREATE INDEX stores_geom_gix ON stores USING gist (geom);
CREATE INDEX ix_stores_city_code ON stores (city_code);
CREATE INDEX ix_stores_city ON stores (city);

-- Items exactly as the chain publishes them. ItemType 1 = global barcode (cross-chain key),
-- ItemType 0 = chain-internal code stored as 'int:<chain_code>:<ItemCode>' with chain_id set.
CREATE TABLE products (
    barcode       TEXT NOT NULL,
    item_type     SMALLINT,
    chain_id      INTEGER,
    name_he       TEXT,
    manufacturer  TEXT,
    brand         TEXT,
    category      TEXT,
    unit_qty      NUMERIC,
    unit_type     TEXT,
    is_weighted   BOOLEAN NOT NULL DEFAULT false,
    updated_at    TIMESTAMPTZ,
    CONSTRAINT products_pkey PRIMARY KEY (barcode),
    CONSTRAINT products_chain_id_fkey FOREIGN KEY (chain_id) REFERENCES chains (id)
);
CREATE INDEX products_name_trgm ON products USING gin (name_he gin_trgm_ops);
CREATE INDEX products_manufacturer_trgm ON products USING gin (manufacturer gin_trgm_ops);
CREATE INDEX ix_products_chain_id ON products (chain_id);
"""

PRICES = """
-- A row is inserted only when the price differs from that store+barcode's latest row.
CREATE TABLE prices (
    store_id     INTEGER NOT NULL,
    barcode      TEXT NOT NULL,
    price        NUMERIC(10, 2) NOT NULL,
    unit_price   NUMERIC(10, 4),
    observed_at  TIMESTAMPTZ NOT NULL,
    CONSTRAINT prices_pkey PRIMARY KEY (store_id, barcode, observed_at),
    CONSTRAINT prices_store_id_fkey FOREIGN KEY (store_id) REFERENCES stores (id),
    CONSTRAINT prices_barcode_fkey FOREIGN KEY (barcode) REFERENCES products (barcode)
);
COMMENT ON COLUMN prices.unit_price IS 'Price per kg or liter; NULL when not derivable';

-- Creates the default index prices_observed_at_idx (observed_at DESC).
SELECT create_hypertable('prices', by_range('observed_at', INTERVAL '7 days'));
-- Price history of one product across all stores (GET /v1/products/{barcode}/history).
CREATE INDEX ix_prices_barcode_observed_at ON prices (barcode, observed_at DESC);

ALTER TABLE prices SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'store_id, barcode',
    timescaledb.compress_orderby = 'observed_at DESC'
);
SELECT add_compression_policy('prices', INTERVAL '30 days');
-- 12 months shown in the app + 1 month margin.
SELECT add_retention_policy('prices', INTERVAL '13 months');
"""

PROMOTIONS = """
CREATE TABLE promotions (
    id                BIGSERIAL,
    store_id          INTEGER NOT NULL,
    promo_code        TEXT NOT NULL,
    description       TEXT,
    reward_type       SMALLINT,
    min_qty           NUMERIC,
    discounted_price  NUMERIC(10, 2),
    discount_rate     NUMERIC,
    club_only         BOOLEAN NOT NULL DEFAULT false,
    is_gift           BOOLEAN NOT NULL DEFAULT false,
    starts_at         TIMESTAMPTZ,
    ends_at           TIMESTAMPTZ,
    updated_at        TIMESTAMPTZ,
    CONSTRAINT promotions_pkey PRIMARY KEY (id),
    CONSTRAINT promotions_store_id_promo_code_key UNIQUE (store_id, promo_code),
    CONSTRAINT promotions_store_id_fkey FOREIGN KEY (store_id) REFERENCES stores (id)
);
COMMENT ON COLUMN promotions.club_only IS 'Club price, shown separately from the public price';
CREATE INDEX ix_promotions_ends_at ON promotions (ends_at);

CREATE TABLE promotion_items (
    promotion_id  BIGINT NOT NULL,
    barcode       TEXT NOT NULL,
    CONSTRAINT promotion_items_pkey PRIMARY KEY (promotion_id, barcode),
    CONSTRAINT promotion_items_promotion_id_fkey FOREIGN KEY (promotion_id)
        REFERENCES promotions (id) ON DELETE CASCADE,
    CONSTRAINT promotion_items_barcode_fkey FOREIGN KEY (barcode) REFERENCES products (barcode)
);
CREATE INDEX ix_promotion_items_barcode ON promotion_items (barcode);
"""

USERS = """
CREATE TABLE users (
    id           UUID NOT NULL DEFAULT gen_random_uuid(),
    device_id    TEXT,
    apple_sub    TEXT,
    home_city    TEXT,
    home_geom    geography(POINT, 4326),
    radius_km    INTEGER NOT NULL DEFAULT 10,
    plan         TEXT NOT NULL DEFAULT 'free',
    apns_token   TEXT,
    club_chains  INTEGER[] NOT NULL DEFAULT '{}',
    channels     TEXT[] NOT NULL DEFAULT '{store,online}',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT users_pkey PRIMARY KEY (id),
    CONSTRAINT users_device_id_key UNIQUE (device_id),
    CONSTRAINT users_apple_sub_key UNIQUE (apple_sub),
    CONSTRAINT users_radius_km_check CHECK (radius_km > 0 AND radius_km <= 50),
    CONSTRAINT users_channels_check CHECK (channels <@ ARRAY['store', 'online']::text[])
);
COMMENT ON COLUMN users.club_chains IS 'chains.id values where the user is a club member';
COMMENT ON COLUMN users.channels IS 'Channels included in comparisons: store, online';

CREATE TABLE favorites (
    user_id       UUID NOT NULL,
    barcode       TEXT NOT NULL,
    target_price  NUMERIC(10, 2),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT favorites_pkey PRIMARY KEY (user_id, barcode),
    CONSTRAINT favorites_user_id_fkey FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT favorites_barcode_fkey FOREIGN KEY (barcode) REFERENCES products (barcode)
);

CREATE TABLE lists (
    id           UUID NOT NULL DEFAULT gen_random_uuid(),
    owner_id     UUID NOT NULL,
    name         TEXT NOT NULL,
    shared_with  UUID[] NOT NULL DEFAULT '{}',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT lists_pkey PRIMARY KEY (id),
    CONSTRAINT lists_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE INDEX ix_lists_owner_id ON lists (owner_id);

CREATE TABLE list_items (
    list_id     UUID NOT NULL,
    barcode     TEXT NOT NULL,
    qty         NUMERIC NOT NULL DEFAULT 1,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT list_items_pkey PRIMARY KEY (list_id, barcode),
    CONSTRAINT list_items_list_id_fkey FOREIGN KEY (list_id) REFERENCES lists (id) ON DELETE CASCADE,
    CONSTRAINT list_items_barcode_fkey FOREIGN KEY (barcode) REFERENCES products (barcode),
    CONSTRAINT list_items_qty_check CHECK (qty > 0)
);

CREATE TABLE receipts (
    id            UUID NOT NULL DEFAULT gen_random_uuid(),
    user_id       UUID NOT NULL,
    store_id      INTEGER,
    total         NUMERIC(10, 2),
    purchased_at  TIMESTAMPTZ,
    items         JSONB,
    CONSTRAINT receipts_pkey PRIMARY KEY (id),
    CONSTRAINT receipts_user_id_fkey FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT receipts_store_id_fkey FOREIGN KEY (store_id) REFERENCES stores (id)
);
CREATE INDEX ix_receipts_user_id ON receipts (user_id);
"""

INGEST = """
CREATE TABLE ingested_files (
    file_name     TEXT NOT NULL,
    chain_slug    TEXT,
    kind          TEXT,
    store_code    TEXT,
    file_ts       TIMESTAMPTZ,
    sha256        TEXT,
    status        TEXT NOT NULL DEFAULT 'queued',
    error         TEXT,
    received_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at  TIMESTAMPTZ,
    CONSTRAINT ingested_files_pkey PRIMARY KEY (file_name),
    CONSTRAINT ingested_files_kind_check
        CHECK (kind IN ('stores', 'price', 'pricefull', 'promo', 'promofull')),
    CONSTRAINT ingested_files_status_check
        CHECK (status IN ('queued', 'done', 'failed', 'skipped'))
);
CREATE INDEX ix_ingested_files_status ON ingested_files (status);
CREATE INDEX ix_ingested_files_processed_at ON ingested_files (processed_at);
"""

VIEWS = """
-- Created WITH DATA (the default) so REFRESH ... CONCURRENTLY works from the first batch.
CREATE MATERIALIZED VIEW current_prices AS
    SELECT DISTINCT ON (store_id, barcode) store_id, barcode, price, unit_price, observed_at
    FROM prices
    ORDER BY store_id, barcode, observed_at DESC;
CREATE UNIQUE INDEX current_prices_pk ON current_prices (store_id, barcode);
CREATE INDEX ix_current_prices_barcode ON current_prices (barcode);

CREATE MATERIALIZED VIEW yearly_min AS
    SELECT DISTINCT ON (barcode) barcode, price AS min_price, store_id, observed_at
    FROM prices
    WHERE observed_at > now() - INTERVAL '1 year'
    ORDER BY barcode, price ASC, observed_at DESC;
CREATE UNIQUE INDEX yearly_min_pk ON yearly_min (barcode);
"""


def upgrade() -> None:
    for block in (
        EXTENSIONS,
        REFERENCE_TABLES,
        PRICES,
        PROMOTIONS,
        USERS,
        INGEST,
        VIEWS,
    ):
        op.execute(block)


def downgrade() -> None:
    op.execute(
        """
        DROP MATERIALIZED VIEW IF EXISTS yearly_min;
        DROP MATERIALIZED VIEW IF EXISTS current_prices;
        DROP TABLE IF EXISTS receipts;
        DROP TABLE IF EXISTS list_items;
        DROP TABLE IF EXISTS lists;
        DROP TABLE IF EXISTS favorites;
        DROP TABLE IF EXISTS users;
        DROP TABLE IF EXISTS promotion_items;
        DROP TABLE IF EXISTS promotions;
        DROP TABLE IF EXISTS ingested_files;
        """
    )
    # Dropping the hypertable removes its chunks and the compression/retention jobs. The
    # explicit removals keep the job table clean even if a policy ever outlives the table.
    op.execute("SELECT remove_retention_policy('prices', if_exists => true)")
    op.execute("SELECT remove_compression_policy('prices', if_exists => true)")
    op.execute(
        """
        DROP TABLE IF EXISTS prices;
        DROP TABLE IF EXISTS products;
        DROP TABLE IF EXISTS stores;
        DROP TABLE IF EXISTS cities;
        DROP TABLE IF EXISTS chains;
        """
    )
