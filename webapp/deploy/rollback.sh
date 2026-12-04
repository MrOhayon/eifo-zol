#!/usr/bin/env bash
# Shopping list — go back to the version that ran before deploy.sh.
#   sudo bash rollback.sh                      code only (default; keeps every change users made since)
#   sudo bash rollback.sh <backup-dir>         same, from a specific backup
#   sudo bash rollback.sh <backup-dir> --with-data
#                                              ALSO restores db.json from the backup. Changes made after the
#                                              deploy are lost. Use only if the data itself is broken.
# The old server reads the v3 db.json fine (it ignores the new fields), so code-only is the normal choice.
set -euo pipefail

SRV=/opt/shopping-server
WEB=/var/www/shopping
SVC=shopping-server
TS=$(date +%Y%m%d-%H%M%S)

die() { printf '\n!! %s\n' "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "run as root"

BK="${1:-}"
if [ -z "$BK" ] || [ "$BK" = --with-data ]; then BK=$(cat /root/attic/shopping-last-backup 2>/dev/null || true); fi
WITH_DATA=0
for a in "$@"; do if [ "$a" = --with-data ]; then WITH_DATA=1; fi; done
[ -n "$BK" ] && [ -f "$BK/opt-shopping-server/server.js" ] && [ -d "$BK/var-www-shopping" ] || die "backup not found: '$BK'"

echo "== rollback from $BK (with data: $WITH_DATA)"

cp -p "$BK/opt-shopping-server/server.js" "$SRV/server.js"

# keep the v3 web folder aside instead of deleting it
mv "$WEB" "$WEB.v3-$TS"
cp -a "$BK/var-www-shopping" "$WEB"
echo "v3 web files kept in $WEB.v3-$TS"

if [ "$WITH_DATA" = 1 ]; then
  systemctl stop "$SVC"
  cp -p "$SRV/db.json" "$SRV/db.json.v3-$TS"
  cp -p "$BK/opt-shopping-server/db.json" "$SRV/db.json"
  echo "db.json restored from backup; the v3 copy is $SRV/db.json.v3-$TS"
fi

systemctl restart "$SVC"
sleep 2
systemctl is-active --quiet "$SVC" && echo "RESULT: rolled back, service active" || echo "RESULT: rolled back, but the service is NOT active"
journalctl -u "$SVC" -n 15 --no-pager
