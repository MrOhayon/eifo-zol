-- Manual refresh of the two materialized views (the parser refreshes them after every batch).
-- Use it after a manual data fix or when /v1/search shows stale prices.
--
--   docker compose exec -T db psql -U eifozol -d eifozol -v ON_ERROR_STOP=1 -f - < infra/refresh-views.sql
--
-- CONCURRENTLY keeps the views readable while they refresh. It needs the unique indexes
-- current_prices_pk / yearly_min_pk (Alembic 0001). Each statement commits on its own, so a
-- failure in the second one keeps the first refresh.
\timing on
REFRESH MATERIALIZED VIEW CONCURRENTLY current_prices;
REFRESH MATERIALIZED VIEW CONCURRENTLY yearly_min;
SELECT 'current_prices' AS view, count(*) AS row_count FROM current_prices
UNION ALL
SELECT 'yearly_min', count(*) FROM yearly_min;
