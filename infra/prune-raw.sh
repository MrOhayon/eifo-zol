#!/usr/bin/env bash
# Daily cleanup of the server's raw-file archive (docker volume mounted at /data/raw).
#
#   infra/prune-raw.sh              delete archived chain files older than KEEP_DAYS days
#
# POST /v1/ingest/files and the server scraper archive every file under
# /data/raw/<SLUG>/<YYYY-MM-DD>/<file>.xml.gz and never delete it. The volume sits on the same
# disk as the DB, so without this script it grows until Postgres stops. Measured on the
# 2026-11-29 sample files: one PriceFull + PromoFull pair per store per day is ~0.5 GB/day
# gzipped for the six chains (Shufersal ~165 MB, Rami Levy ~100 MB, Carrefour ~70 MB,
# Mahsani Ashuk ~60 MB, Victory ~35 MB, Yohananof ~30 MB). KEEP_DAYS=14 keeps ~7 GB.
#
# Age is the file's mtime (when it was archived), not the date folder: a late upload of an old
# file lands in an old date folder and must survive until the parser has loaded it. The DB
# keeps everything the app needs; the raw files are only for re-processing.
# /data/raw/_state (the server scraper's download/delivery ledgers) is never touched.
#
# Environment (all optional):
#   KEEP_DAYS     delete files archived more than this many days ago, default 14 (0 = keep all)
#   DRY_RUN       1 = only print what would be deleted
#   ARCHIVE_DIR   prune this host directory directly instead of the compose rawdata volume
#
# Cron (root), daily 04:30 server time, see infra/deploy.he.md step 11:
#   30 4 * * * bash /opt/eifo-zol/infra/prune-raw.sh >> /var/log/eifo-zol-prune.log 2>&1
set -Eeuo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KEEP_DAYS="${KEEP_DAYS:-14}"
DRY_RUN="${DRY_RUN:-0}"
ARCHIVE_DIR="${ARCHIVE_DIR:-}"

log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
fail() { log "ERROR: $*"; exit 1; }
trap 'log "ERROR: prune failed at line $LINENO (exit $?)" >&2' ERR

[[ "$KEEP_DAYS" =~ ^[0-9]+$ ]] || fail "KEEP_DAYS must be a whole number, got '$KEEP_DAYS'"
[[ "$DRY_RUN" =~ ^[01]$ ]] || fail "DRY_RUN must be 0 or 1, got '$DRY_RUN'"
if [[ "$KEEP_DAYS" -eq 0 ]]; then
    log "KEEP_DAYS=0: keeping everything"
    exit 0
fi

# Runs inside the container (POSIX sh, GNU find). $1 archive root, $2 keep days, $3 dry run.
# Only <SLUG>/<date>/<file>.gz (depth 3) is deleted, never anything under <root>/_* (state,
# quarantine). -mtime +N = archived more than N full days ago. Empty date folders go too.
# Prints "<deleted count> <size before> <size after>".
# shellcheck disable=SC2016
PRUNE='
set -eu
root="$1"; keep="$2"; dry="$3"
[ -d "$root" ] || { echo "archive $root not found" >&2; exit 1; }
before="$(du -sh "$root" | cut -f1)"
if [ "$dry" = 1 ]; then
    n="$(find "$root" -mindepth 3 -maxdepth 3 -type f -name "*.gz" -mtime "+$keep" -not -path "$root/_*" -print | wc -l)"
else
    n="$(find "$root" -mindepth 3 -maxdepth 3 -type f -name "*.gz" -mtime "+$keep" -not -path "$root/_*" -print -delete | wc -l)"
    find "$root" -mindepth 2 -maxdepth 2 -type d -empty -not -path "$root/_*" -delete
fi
echo "$n $before $(du -sh "$root" | cut -f1)"
'

if [[ -n "$ARCHIVE_DIR" ]]; then
    result="$(sh -c "$PRUNE" sh "$ARCHIVE_DIR" "$KEEP_DAYS" "$DRY_RUN")"
else
    command -v docker >/dev/null || fail "docker not found in PATH"
    cd "$REPO_DIR"
    # The app image (uid 10001 owns the archive) with the same rawdata volume as api and
    # parser-worker. --no-deps: never start or restart other services from cron.
    result="$(docker compose --project-directory "$REPO_DIR" run --rm --no-deps -T \
        parser-worker sh -c "$PRUNE" sh /data/raw "$KEEP_DAYS" "$DRY_RUN")"
fi

read -r deleted before after <<< "$result"
if [[ "$DRY_RUN" == "1" ]]; then
    log "dry run, keep ${KEEP_DAYS}d: would delete $deleted file(s); archive size $before"
else
    log "keep ${KEEP_DAYS}d: deleted $deleted file(s); archive $before -> $after"
fi
