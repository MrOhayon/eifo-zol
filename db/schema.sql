-- איפה זול? — initial schema (source of truth until Alembic migrations take over)
-- Apply: psql "$DATABASE_URL" -f db/schema.sql
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Reference data
CREATE TABLE chains (id SERIAL PRIMARY KEY, chain_code TEXT UNIQUE, name_he TEXT, logo_url TEXT);
-- channel: 'store' = physical branch, 'online' = the chain's delivery site (published as its own store code)
CREATE TABLE stores (id SERIAL PRIMARY KEY, chain_id INT REFERENCES chains, store_code TEXT,
  channel TEXT NOT NULL DEFAULT 'store' CHECK (channel IN ('store','online')),
  name TEXT, city TEXT, address TEXT, geom GEOGRAPHY(POINT), UNIQUE (chain_id, store_code));
-- Items exactly as the chain publishes them. ItemType 1 = global barcode (shared key across chains),
-- ItemType 0 = chain-internal code (produce, weighted, in-house items) stored as 'int:<chain_code>:<ItemCode>'
CREATE TABLE products (barcode TEXT PRIMARY KEY, item_type SMALLINT, chain_id INT REFERENCES chains,
  name_he TEXT, manufacturer TEXT, brand TEXT, category TEXT,
  unit_qty NUMERIC, unit_type TEXT, is_weighted BOOLEAN DEFAULT false);

-- Time series (TimescaleDB hypertable)
CREATE TABLE prices (store_id INT REFERENCES stores, barcode TEXT REFERENCES products,
  price NUMERIC(10,2), unit_price NUMERIC(10,4), observed_at TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (store_id, barcode, observed_at));
SELECT create_hypertable('prices', 'observed_at');

CREATE TABLE promotions (id BIGSERIAL PRIMARY KEY, store_id INT REFERENCES stores, promo_code TEXT,
  description TEXT, min_qty NUMERIC, discounted_price NUMERIC(10,2), discount_rate NUMERIC,
  club_only BOOLEAN NOT NULL DEFAULT false,  -- club price shown separately from the public price
  starts_at TIMESTAMPTZ, ends_at TIMESTAMPTZ);
CREATE TABLE promotion_items (promotion_id BIGINT REFERENCES promotions, barcode TEXT REFERENCES products,
  PRIMARY KEY (promotion_id, barcode));

-- Users
CREATE TABLE users (id UUID PRIMARY KEY, apple_sub TEXT UNIQUE, home_city TEXT,
  home_geom GEOGRAPHY(POINT), radius_km INT DEFAULT 10, plan TEXT DEFAULT 'free', apns_token TEXT,
  club_chains INT[] DEFAULT '{}',               -- chains where the user is a club member
  channels TEXT[] DEFAULT '{store,online}');    -- which channels to include in comparisons
CREATE TABLE favorites (user_id UUID REFERENCES users, barcode TEXT REFERENCES products,
  target_price NUMERIC(10,2), PRIMARY KEY (user_id, barcode));
CREATE TABLE lists (id UUID PRIMARY KEY, owner_id UUID REFERENCES users, name TEXT, shared_with UUID[]);
CREATE TABLE list_items (list_id UUID REFERENCES lists, barcode TEXT REFERENCES products, qty NUMERIC DEFAULT 1,
  PRIMARY KEY (list_id, barcode));
CREATE TABLE receipts (id UUID PRIMARY KEY, user_id UUID REFERENCES users, store_id INT REFERENCES stores,
  total NUMERIC(10,2), purchased_at TIMESTAMPTZ, items JSONB);

-- Fast lookups: current price per store, yearly minimum per product
CREATE MATERIALIZED VIEW current_prices AS
  SELECT DISTINCT ON (store_id, barcode) store_id, barcode, price, observed_at
  FROM prices ORDER BY store_id, barcode, observed_at DESC;
CREATE MATERIALIZED VIEW yearly_min AS
  SELECT DISTINCT ON (barcode) barcode, price AS min_price, store_id, observed_at
  FROM prices WHERE observed_at > now() - INTERVAL '1 year'
  ORDER BY barcode, price ASC, observed_at DESC;

-- Hebrew/brand search
CREATE INDEX IF NOT EXISTS products_name_trgm ON products USING gin (name_he gin_trgm_ops);
CREATE INDEX IF NOT EXISTS stores_geom_gix ON stores USING gist (geom);
CREATE UNIQUE INDEX IF NOT EXISTS current_prices_pk ON current_prices (store_id, barcode);
CREATE UNIQUE INDEX IF NOT EXISTS yearly_min_pk ON yearly_min (barcode);
