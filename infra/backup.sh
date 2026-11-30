#!/usr/bin/env bash
# Daily PostgreSQL backup of the eifo-zol DB (docker compose service "db").
#
#   infra/backup.sh                 dump to $BACKUP_DIR/eifozol-YYYY-MM-DD_HHMMSS.dump
#
# Environment (all optional):
#   BACKUP_DIR       default /var/backups/eifo-zol
#   RETENTION_DAYS   delete dumps older than this many days, default 14
#
# Cron (root), daily 03:15 server time, see infra/deploy.he.md:
#   15 3 * * * bash /opt/eifo-zol/infra/backup.sh >> /var/log/eifo-zol-backup.log 2>&1
#
# Format: pg_dump custom format (-Fc), compressed. Restore needs TimescaleDB's
# pre/post-restore calls; the exact restore commands are in infra/deploy.he.md.
set -Eeuo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/eifo-zol}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"

log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
fail() { log "ERROR: $*"; exit 1; }
trap 'log "ERROR: backup failed at line $LINENO (exit $?)" >&2' ERR

[[ "$RETENTION_DAYS" =~ ^[0-9]+$ ]] || fail "RETENTION_DAYS must be a whole number, got '$RETENTION_DAYS'"
command -v docker >/dev/null || fail "docker not found in PATH"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

# One backup at a time (cron plus a manual run must not write the same files).
exec 9>"$BACKUP_DIR/.lock"
flock -n 9 || fail "another backup is still running"

cd "$REPO_DIR"
compose() { docker compose --project-directory "$REPO_DIR" "$@"; }

compose exec -T db pg_isready -h 127.0.0.1 -q || fail "db container is not running or not ready"

stamp="$(date '+%Y-%m-%d_%H%M%S')"
final="$BACKUP_DIR/eifozol-$stamp.dump"
tmp="$final.partial"
trap 'rm -f "$tmp"' EXIT

log "dumping to $final"
# Credentials come from the db container's own environment, so this script never reads .env.
# pg_dump prints a "circular foreign-key constraints ... continuous_agg" warning for the
# TimescaleDB catalog on every run; it is expected and the dump restores fine (deploy.he.md).
compose exec -T db bash -c \
    'PGPASSWORD="$POSTGRES_PASSWORD" exec pg_dump -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --compress=6' \
    > "$tmp"

[[ -s "$tmp" ]] || fail "pg_dump produced an empty file"
# Make sure the archive is readable before it replaces anything.
compose exec -T db pg_restore --list < "$tmp" > /dev/null || fail "pg_restore cannot read the new dump"

chmod 600 "$tmp"
mv "$tmp" "$final"
trap - EXIT
log "done: $(du -h "$final" | cut -f1) $final"

deleted="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'eifozol-*.dump' -mtime +"$RETENTION_DAYS" -print -delete | wc -l)"
log "retention ${RETENTION_DAYS}d: deleted $deleted old dump(s); kept $(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'eifozol-*.dump' | wc -l)"
