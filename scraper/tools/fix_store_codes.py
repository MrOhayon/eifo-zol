"""Repair data loaded under a header StoreID that differs from the file name's store.

Before :func:`scraper.parsers.pipeline.file_store_code`, a Price / Promo file was loaded
under the ``StoreID`` in its header. Yayno Bitan / Carrefour PriceFull files carry an
older store code there (``PriceFull7290055700007-001-426-...`` says 232), so:

* prices landed on minimal store rows with no name or city (232, 204, 104, ...), which
  location queries never return, while the real branch (426) had no prices;
* some header codes are another real branch's code (file 464 says 417), so that branch
  shows the other branch's products and prices, and ``current_prices`` keeps them
  (it holds the newest row of every barcode ever loaded for a store);
* ``ingested_files.store_code`` holds the header code, so the real branch's own file can
  look older than "its" newest file and be treated as stale.

This tool finds every ``ingested_files`` row whose ``store_code`` differs from its file
name's store code and, with ``--apply``, in one transaction:

1. deletes the prices, promotion items and promotions of every store (of that chain)
   whose code appears as such a header code, i.e. every store that received another
   store's rows;
2. deletes those stores' rows when they are minimal rows (no name and no city, never
   listed by a Stores file) and nothing else refers to them;
3. sets ``store_code`` of the affected ``ingested_files`` rows to the file name's code
   and clears their ``sha256``, so the next delivery of the same files is loaded again.

Then it refreshes ``current_prices`` and ``yearly_min``. The stores' data comes back
with the next hourly files (or reload them now with ``scraper.tools.reload_latest``).
Without ``--apply`` it only prints what it would do. It is safe to run again: once the
rows are fixed nothing matches.

Run from the repo root, with ``DATABASE_URL`` set::

    python -m scraper.tools.fix_store_codes            # dry run
    python -m scraper.tools.fix_store_codes --apply

On the server (compose: the ``parser-worker`` service runs the app image, which has the
``scraper`` package and ``DATABASE_URL``)::

    docker compose run --rm parser-worker python -m scraper.tools.fix_store_codes
    docker compose run --rm parser-worker python -m scraper.tools.fix_store_codes --apply

Order after a deploy that needs it: migrations (``docker compose up -d``), this tool,
``scraper.tools.rekey_chain_plu``, then ``scraper.tools.reload_latest`` (infra/deploy.he.md).
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from scraper.parsers.common import parse_file_name
from scraper.parsers.load import connect
from scraper.parsers.pipeline import refresh_views


def find_mismatches(conn) -> list[tuple[str, str, str, str]]:  # noqa: ANN001
    """``[(file_name, chain_slug, stored_code, file_code), ...]``."""
    rows = conn.execute(
        """
        SELECT file_name, chain_slug, store_code FROM ingested_files
        WHERE kind IN ('price', 'pricefull', 'promo', 'promofull')
          AND store_code IS NOT NULL AND chain_slug IS NOT NULL
        """
    ).fetchall()
    out = []
    for file_name, slug, stored in rows:
        info = parse_file_name(file_name)
        if info.store_code is not None and info.store_code != stored:
            out.append((file_name, slug, stored, info.store_code))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="write the changes")
    args = parser.parse_args(argv)

    conn = connect()
    mismatches = find_mismatches(conn)
    if not mismatches:
        print("no ingested file has a store code that differs from its file name")
        conn.rollback()
        return 0
    polluted: dict[str, set[str]] = defaultdict(set)
    for _, slug, stored, _ in mismatches:
        polluted[slug].add(stored)
    print(f"{len(mismatches)} files were loaded under another store code")
    stores = conn.execute(
        """
        SELECT s.id, c.slug, s.store_code, s.name IS NULL AND s.city IS NULL,
               (SELECT count(*) FROM current_prices cp WHERE cp.store_id = s.id)
        FROM stores s JOIN chains c ON c.id = s.chain_id
        WHERE (c.slug, s.store_code) IN (SELECT * FROM unnest(%s::text[], %s::text[]))
        ORDER BY c.slug, s.store_code
        """,
        (
            [slug for slug, codes in polluted.items() for _ in codes],
            [code for codes in polluted.values() for code in codes],
        ),
    ).fetchall()
    for _, slug, code, minimal, priced in stores:
        kind = "minimal row" if minimal else "real store"
        print(f"  {slug} {code}: {kind}, {priced} current prices to clear")
    if not args.apply:
        print("dry run; pass --apply to write")
        conn.rollback()
        return 0

    ids = [row[0] for row in stores]
    minimal_ids = [row[0] for row in stores if row[3]]
    with conn.transaction():
        conn.execute(
            """
            DELETE FROM promotion_items pi USING promotions p
            WHERE pi.promotion_id = p.id AND p.store_id = ANY(%s)
            """,
            (ids,),
        )
        conn.execute("DELETE FROM promotions WHERE store_id = ANY(%s)", (ids,))
        deleted = conn.execute("DELETE FROM prices WHERE store_id = ANY(%s)", (ids,)).rowcount
        removed = conn.execute(
            """
            DELETE FROM stores s WHERE s.id = ANY(%s)
              AND NOT EXISTS (SELECT 1 FROM receipts r WHERE r.store_id = s.id)
            """,
            (minimal_ids,),
        ).rowcount
        for file_name, _, _, file_code in mismatches:
            conn.execute(
                "UPDATE ingested_files SET store_code = %s, sha256 = NULL WHERE file_name = %s",
                (file_code, file_name),
            )
    conn.commit()
    print(f"deleted {deleted} price rows, removed {removed} minimal store rows,")
    print(f"re-keyed {len(mismatches)} ingested files; refreshing the views ...")
    conn.close()
    refresh_views()
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
