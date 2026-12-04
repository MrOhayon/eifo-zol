"""Download PriceFull files from Israeli supermarket chains with il-supermarket-scraper.

Usage::

    python scrape.py [--chains SHUFERSAL,RAMI_LEVY,...] [--limit-stores 3]
                     [--out-dir catalog/raw] [--days-back 1] [--prune-days 7] [--dry-run]

Files land in ``<out-dir>/<ChainFolder>/PriceFull<chain>-<sub>-<store>-<date>....xml``
(already un-gzipped by the library). The library remembers what it downloaded in a
JSON status database under ``<out-dir>/status``, so a second run on the same day
downloads only files that are new. ``extract.py`` reads the newest file per store,
so older days left in ``<out-dir>`` do no harm; ``--prune-days`` deletes them.

``--limit-stores`` is the library's ``limit``: the number of PriceFull files (one
file = one store) downloaded per chain per run.

The package (PyPI ``il-supermarket-scraper``, module ``il_supermarket_scarper``) is
pinned in requirements.txt; the usage mirrors scraper/runner/run.py in this repo.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

CATALOG_DIR = Path(__file__).resolve().parent
DEFAULT_OUT_DIR = CATALOG_DIR / "raw"
DEFAULT_CHAINS = (
    "SHUFERSAL",
    "RAMI_LEVY",
    "YOHANANOF",
    "VICTORY_NEW_SOURCE",
    "YAYNO_BITAN_AND_CARREFOUR",
    "MAHSANI_ASHUK_NEW_SOURCE",
)
ISRAEL_TZ = timezone(timedelta(hours=2))  # file dates only; a 1-hour DST error is covered by days_back


def build_file_name_regex(days_back: int | None, today: datetime | None = None) -> str:
    """Regex for the library's ``file_name_regex`` (``re.search`` on the listed name).

    Rejects names whose chain code is ``0000000000000`` (stale Yohananof legacy files)
    and, with ``days_back``, keeps only names dated today or in the last ``days_back``
    days.
    """
    no_zero_chain = r"(?![A-Za-z]+0{13}(?!\d))"
    if days_back is None:
        return rf"^{no_zero_chain}"
    day = (today or datetime.now(ISRAEL_TZ)).date()
    dates = "|".join((day - timedelta(days=offset)).strftime("%Y%m%d") for offset in range(days_back + 1))
    return rf"^{no_zero_chain}.*-(?:{dates})"


def parse_chains(raw: str | None) -> list[str]:
    if not raw:
        return list(DEFAULT_CHAINS)
    return [part.strip().upper() for part in raw.split(",") if part.strip()]


def validate_chains(names: list[str]) -> list[str]:
    """Check the names against the library's ``ScraperFactory``; raise ``SystemExit`` on error."""
    from il_supermarket_scarper.scrappers_factory import ScraperFactory

    active = set(ScraperFactory.all_scrapers_name())
    bad = [name for name in names if name not in active]
    if bad:
        known = ", ".join(sorted(active))
        raise SystemExit(f"error: unknown or disabled chain(s): {', '.join(bad)}\nknown: {known}")
    result: list[str] = []
    for name in names:
        if name not in result:
            result.append(name)
    if not result:
        raise SystemExit("error: no chain selected")
    return result


def folder_name(chain: str) -> str:
    from il_supermarket_scarper.utils.scraping.folders_name import DumpFolderNames

    return DumpFolderNames[chain].value


def prune(out_dir: Path, days: int) -> int:
    """Delete downloaded price files older than ``days`` days. Returns the count."""
    if days <= 0 or not out_dir.is_dir():
        return 0
    cutoff = time.time() - days * 86400
    removed = 0
    for path in out_dir.rglob("*"):
        if (
            path.is_file()
            and path.name != "logging.log"
            and "status" not in path.parts[len(out_dir.parts):]
            and path.stat().st_mtime < cutoff
        ):
            path.unlink()
            removed += 1
    return removed


def scrape(chains: list[str], out_dir: Path, limit: int | None, regex: str, processes: int) -> list[Path]:
    from il_supermarket_scarper.scrapper_runner import MainScrapperRunner
    from il_supermarket_scarper.utils.files.file_types import FileTypesFilters

    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    runner = MainScrapperRunner(
        enabled_scrapers=list(chains),
        multiprocessing=max(1, min(processes, len(chains))),
        output_configuration={"output_mode": "disk", "base_storage_path": str(out_dir)},
        status_configuration={"database_type": "json", "base_path": str(out_dir / "status")},
    )
    runner.run(
        limit=limit,
        files_types=[FileTypesFilters.PRICE_FULL_FILE.name],
        file_name_regex=regex,
        when_date=None,
        single_pass=True,
    )
    return sorted(
        p for p in out_dir.rglob("*")
        if p.is_file()
        and p.name != "logging.log"
        and "status" not in p.parts[len(out_dir.parts):]
        and p.stat().st_mtime >= started - 1
    )


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    parser = argparse.ArgumentParser(description="Download PriceFull files for the product catalog")
    parser.add_argument("--chains", help=f"comma list of ScraperFactory names (default: {','.join(DEFAULT_CHAINS)})")
    parser.add_argument("--limit-stores", type=int, default=3, help="PriceFull files (stores) per chain; 0 = all (default 3)")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help=f"download folder (default {DEFAULT_OUT_DIR})")
    parser.add_argument("--days-back", type=int, default=1, help="accept files dated today and N days back; -1 = any date (default 1)")
    parser.add_argument("--prune-days", type=int, default=7, help="delete downloads older than N days first; 0 = keep (default 7)")
    parser.add_argument("--processes", type=int, default=3, help="chains scraped in parallel (default 3)")
    parser.add_argument("--dry-run", action="store_true", help="validate and print the plan; no network, no files")
    args = parser.parse_args(argv)

    out_dir = args.out_dir.resolve()
    # The library opens "logging.log" in the current directory on import: keep it in
    # the download folder (or the temp folder on a dry run), never in the project.
    log_dir = Path(tempfile.gettempdir()) if args.dry_run else out_dir
    log_dir.mkdir(parents=True, exist_ok=True)
    os.chdir(log_dir)

    chains = validate_chains(parse_chains(args.chains))
    limit = None if args.limit_stores <= 0 else args.limit_stores
    days_back = None if args.days_back < 0 else args.days_back
    regex = build_file_name_regex(days_back)

    print(f"chains: {', '.join(chains)}")
    for chain in chains:
        print(f"  {chain:<28} -> {out_dir / folder_name(chain)}")
    print(f"file type: PriceFull, per chain: {limit or 'all'}, name regex: {regex}")
    print(f"status db: {out_dir / 'status'}, prune older than: {args.prune_days or 'never'} days")
    if args.dry_run:
        print("dry run: nothing downloaded")
        return 0

    removed = prune(out_dir, args.prune_days)
    if removed:
        print(f"pruned {removed} old files")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    files = scrape(chains, out_dir, limit, regex, args.processes)
    print(f"downloaded {len(files)} new files")
    for path in files:
        print(f"  {path.relative_to(out_dir)}")
    return 0


if __name__ == "__main__":  # required: the library uses multiprocessing (spawn on Windows)
    raise SystemExit(main())
