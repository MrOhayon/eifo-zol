"""Move chain-own produce / service codes from a shared key to each chain's own key.

Chains publish their own codes in the block ``7290000000000``-``7290000000999`` as
ItemType 1 (a "global" barcode), and the codes collide across chains: Shufersal
7290000000138 is white cabbage and Rami Levy's is sweet potato; 7290000000091 is red
pepper at Shufersal, the delivery fee at Rami Levy and a toy drone at Yohananof. Under one
shared ``products`` row, Shufersal's cabbage was named "בטטה" and priced as sweet potato.

:func:`scraper.parsers.common.product_key` now stores such a code as
``int:<chain_code>:<ItemCode>`` (ItemType 0), like any internal code. Rows loaded before
that change still sit under the shared key, and ``current_prices`` keeps a store's last
row of a barcode until a newer one arrives, so they would stay priced forever. This tool,
with ``--apply``, in one transaction:

1. creates, for every chain whose stores have prices or promotion items under a block
   code, the product ``int:<chain_code>:<code>`` as a placeholder row (no name, size or
   manufacturer): the chain's next price file fills it whole (see
   :func:`scraper.parsers.product_merge.merge_product`);
2. moves those ``prices`` rows and ``promotion_items`` rows to the chain's key;
3. deletes the shared product rows that nothing else refers to (a favorite or a list
   item that points at one keeps it, without prices).

Then it refreshes ``current_prices`` and ``yearly_min``. Names, sizes and the
``is_weighted`` flag of the new rows arrive with the next price file of each chain (or
reload the latest PriceFull files with ``process_file(..., force=True)``). Without
``--apply`` it only prints what it would do. Safe to run again: once moved, nothing
matches. Run it after the scraper with the new ``product_key`` is deployed, otherwise
the next hourly file writes the shared keys again.

Run from the repo root, with ``DATABASE_URL`` set::

    python -m scraper.tools.rekey_chain_plu            # dry run
    python -m scraper.tools.rekey_chain_plu --apply

On the server (compose: the ``parser-worker`` service runs the app image, which has the
``scraper`` package and ``DATABASE_URL``)::

    docker compose run --rm parser-worker python -m scraper.tools.rekey_chain_plu
    docker compose run --rm parser-worker python -m scraper.tools.rekey_chain_plu --apply

Order after a deploy that needs it: migrations (``docker compose up -d``),
``scraper.tools.fix_store_codes``, this tool, then ``scraper.tools.reload_latest``
(infra/deploy.he.md).
"""

from __future__ import annotations

import argparse
import sys

from scraper.parsers.common import normalize_chain_code
from scraper.parsers.load import connect
from scraper.parsers.pipeline import refresh_views

BLOCK_PATTERN = "^7290000000[0-9]{3}$"
"""SQL regex of :func:`scraper.parsers.common.is_chain_plu` codes."""


def find_pairs(conn) -> list[tuple[str, int, str]]:  # noqa: ANN001
    """``[(shared_key, chain_id, chain_key), ...]`` for every chain with rows under a
    block code."""
    rows = conn.execute(
        """
        WITH used AS (
            SELECT DISTINCT p.barcode, s.chain_id
            FROM prices p JOIN stores s ON s.id = p.store_id
            WHERE p.barcode ~ %(pattern)s
            UNION
            SELECT DISTINCT pi.barcode, s.chain_id
            FROM promotion_items pi
            JOIN promotions pr ON pr.id = pi.promotion_id
            JOIN stores s ON s.id = pr.store_id
            WHERE pi.barcode ~ %(pattern)s
        )
        SELECT u.barcode, u.chain_id, c.chain_code
        FROM used u JOIN chains c ON c.id = u.chain_id
        ORDER BY u.barcode, u.chain_id
        """,
        {"pattern": BLOCK_PATTERN},
    ).fetchall()
    out = []
    for barcode, chain_id, chain_code in rows:
        chain = normalize_chain_code(chain_code)
        if chain is None:
            raise ValueError(f"chain {chain_id} has no usable chain code ({chain_code!r})")
        out.append((barcode, chain_id, f"int:{chain}:{barcode}"))
    return out


def _referencing_tables(conn) -> list[tuple[str, str]]:  # noqa: ANN001
    """``[(table, column), ...]`` of every foreign key to ``products.barcode`` other than
    ``prices`` and ``promotion_items``."""
    rows = conn.execute(
        """
        SELECT cl.relname, att.attname
        FROM pg_constraint con
        JOIN pg_class cl ON cl.oid = con.conrelid
        JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = con.conkey[1]
        WHERE con.contype = 'f' AND con.confrelid = 'products'::regclass
          AND cl.relname NOT IN ('prices', 'promotion_items')
          AND cl.relnamespace = 'public'::regnamespace
        """
    ).fetchall()
    return [(table, column) for table, column in rows]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="write the changes")
    args = parser.parse_args(argv)

    conn = connect()
    pairs = find_pairs(conn)
    shared = sorted({old for old, _, _ in pairs})
    stale = conn.execute(
        "SELECT count(*) FROM products WHERE barcode ~ %s", (BLOCK_PATTERN,)
    ).fetchone()[0]
    if not pairs and not stale:
        print("no product is stored under a shared chain-own code")
        conn.rollback()
        return 0
    print(f"{len(shared)} shared codes with rows, {len(pairs)} (code, chain) keys to create;")
    print(f"{stale} shared product rows in the block")
    for old, chain_id, new in pairs[:20]:
        print(f"  {old} chain {chain_id} -> {new}")
    if not args.apply:
        print("dry run; pass --apply to write")
        conn.rollback()
        return 0

    with conn.transaction(), conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE rekey (old TEXT, chain_id INT, new TEXT) ON COMMIT DROP")
        with cur.copy("COPY rekey (old, chain_id, new) FROM STDIN") as copy:
            for row in pairs:
                copy.write_row(row)
        cur.execute(
            """
            INSERT INTO products (barcode, item_type, chain_id, updated_at)
            SELECT new, 0, chain_id, now() FROM rekey
            ON CONFLICT (barcode) DO NOTHING
            """
        )
        created = cur.rowcount
        cur.execute(
            """
            INSERT INTO prices (store_id, barcode, price, unit_price, observed_at)
            SELECT p.store_id, r.new, p.price, p.unit_price, p.observed_at
            FROM prices p
            JOIN stores s ON s.id = p.store_id
            JOIN rekey r ON r.old = p.barcode AND r.chain_id = s.chain_id
            ON CONFLICT DO NOTHING
            """
        )
        moved_prices = cur.rowcount
        cur.execute(
            """
            INSERT INTO promotion_items (promotion_id, barcode)
            SELECT pi.promotion_id, r.new
            FROM promotion_items pi
            JOIN promotions pr ON pr.id = pi.promotion_id
            JOIN stores s ON s.id = pr.store_id
            JOIN rekey r ON r.old = pi.barcode AND r.chain_id = s.chain_id
            ON CONFLICT DO NOTHING
            """
        )
        moved_items = cur.rowcount
        cur.execute("DELETE FROM prices WHERE barcode ~ %s", (BLOCK_PATTERN,))
        deleted_prices = cur.rowcount
        cur.execute("DELETE FROM promotion_items WHERE barcode ~ %s", (BLOCK_PATTERN,))
        keep = " ".join(
            f"AND NOT EXISTS (SELECT 1 FROM {table} x WHERE x.{column} = p.barcode)"
            for table, column in _referencing_tables(conn)
        )
        cur.execute(f"DELETE FROM products p WHERE p.barcode ~ %s {keep}", (BLOCK_PATTERN,))
        removed = cur.rowcount
    conn.commit()
    print(
        f"created {created} chain keys; moved {moved_prices} price rows (deleted"
        f" {deleted_prices} under shared keys) and {moved_items} promotion items;"
    )
    print(f"removed {removed} shared product rows; refreshing the views ...")
    conn.close()
    refresh_views()
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
