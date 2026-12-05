#!/usr/bin/env bash
# Shopping list (eifo-zol webapp) — updates the EXISTING deployment in place.
# Run as root, either from a git checkout:   sudo bash <checkout>/webapp/deploy/deploy.sh
# or from a package built by deploy/build.py: sudo bash deploy.sh
# The live domain is read from the server's own nginx config (or SHOP_DOMAIN=...); it is not stored in git.
#
# Order: checks → preflight (new server on a COPY of the data, port 3093) → backup →
# install files → restart → verify. Nothing in production changes until the preflight passes.
# If the service does not come up after the restart, it rolls back automatically.
#
# Never touches: nginx, node_modules, package.json, the systemd unit, certificates.
set -euo pipefail

SRV=/opt/shopping-server
WEB=/var/www/shopping
SVC=shopping-server
PORT=3003
PRE_PORT=3093
HERE="$(cd "$(dirname "$0")" && pwd)"
# app root: the package folder itself, or webapp/ when run from a git checkout (deploy.sh lives in webapp/deploy/)
APP="$HERE"; [ -d "$APP/server" ] || APP="$(cd "$HERE/.." && pwd)"
DOMAIN="${SHOP_DOMAIN:-}"
if [ -z "$DOMAIN" ]; then
  CONF=$(grep -ls "127.0.0.1:$PORT" /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*.conf 2>/dev/null | head -1 || true)
  if [ -n "$CONF" ]; then DOMAIN=$(grep -m1 -oE 'server_name[[:space:]]+[^;[:space:]]+' "$CONF" | awk '{print $2}' || true); fi
fi
COMMIT=package
if git -c safe.directory='*' -C "$APP" rev-parse HEAD >/dev/null 2>&1; then COMMIT=$(git -c safe.directory='*' -C "$APP" rev-parse HEAD); fi
TS=$(date +%Y%m%d-%H%M%S)
BK=/root/attic/shopping-before-v3-$TS

say() { printf '\n== %s\n' "$*"; }
die() { printf '\n!! %s\n' "$*" >&2; exit 1; }

wait_up() { # $1 = port; succeeds when the v3 page is served
  for _ in $(seq 1 30); do
    sleep 0.5
    if curl -fs "http://127.0.0.1:$1/" | grep -q 'css/app.css'; then return 0; fi
  done
  return 1
}

# ---------------------------------------------------------------- 1. checks
say "1/7 checks"
[ "$(id -u)" = 0 ] || die "run as root (sudo bash deploy.sh)"
[ -f "$SRV/server.js" ] && [ -f "$SRV/db.json" ] || die "$SRV is not the existing deployment (server.js/db.json missing)"
[ -d "$SRV/node_modules/ws" ] || die "$SRV/node_modules/ws missing"
[ -f "$WEB/index.html" ] || die "$WEB/index.html missing"
systemctl cat "$SVC" >/dev/null 2>&1 || die "systemd service $SVC not found"
command -v curl >/dev/null || die "curl is required"
if [ -f "$HERE/SHA256SUMS" ]; then (cd "$HERE" && sha256sum -c --quiet SHA256SUMS) || die "package files do not match SHA256SUMS (damaged copy?)"; fi
echo "source: $APP (commit $COMMIT)"
echo "domain: ${DOMAIN:-<not found: the https check will be skipped>}"
if ss -ltn 2>/dev/null | grep -q ":$PRE_PORT "; then die "port $PRE_PORT is busy (needed for the preflight)"; fi

NODE=$(systemctl show "$SVC" -p ExecStart --value 2>/dev/null | grep -oE 'path=[^ ;]+' | head -1 | cut -d= -f2 || true)
if [ -z "${NODE:-}" ] || [ ! -x "$NODE" ]; then NODE=/opt/node/bin/node; fi
[ -x "$NODE" ] || NODE=$(command -v node) || die "node binary not found"
NODE_MAJOR=$("$NODE" -p 'process.versions.node.split(".")[0]')
echo "node: $NODE $("$NODE" -v)"
[ "$NODE_MAJOR" -ge 18 ] || die "Node $NODE_MAJOR is too old (v3 needs Node 18+)"
"$NODE" --check "$APP/server/server.js" || die "server.js syntax check failed"

SVC_USER=$(systemctl show "$SVC" -p User --value 2>/dev/null || true)
[ -n "$SVC_USER" ] || SVC_USER=root
echo "service user: $SVC_USER"

# ---------------------------------------------------------------- 2. preflight
say "2/7 preflight: new server on a COPY of the live data (port $PRE_PORT)"
PRE=$(mktemp -d /tmp/shop-pre.XXXXXX)
mkdir -p "$PRE/srv/data" "$PRE/data"
cp "$APP/server/server.js" "$PRE/srv/server.js"
cp "$APP/server/data/catalog.json" "$PRE/srv/data/catalog.json"
ln -s "$SRV/node_modules" "$PRE/srv/node_modules"
cp -p "$SRV/db.json" "$PRE/data/db.json"
if [ -d "$SRV/uploads" ]; then cp -a "$SRV/uploads" "$PRE/data/uploads"; fi
PORT=$PRE_PORT WEB_DIR="$APP/web" DATA_DIR="$PRE/data" "$NODE" "$PRE/srv/server.js" >"$PRE/log" 2>&1 &
PRE_PID=$!
PRE_OK=0
if wait_up "$PRE_PORT"; then PRE_OK=1; sleep 2; fi   # give the catalog time to load
kill "$PRE_PID" 2>/dev/null || true
wait "$PRE_PID" 2>/dev/null || true
cat "$PRE/log"
[ "$PRE_OK" = 1 ] || die "preflight failed — production was NOT changed (log above, data copy in $PRE)"
grep -q 'v3' "$PRE/log" || die "preflight did not report v3 — production was NOT changed"
if grep -qE 'uncaught-exception|unhandled-rejection|handler-error|categories.js not found' "$PRE/log"; then
  die "preflight logged errors — production was NOT changed (log above)"
fi
grep -qE 'catalog: [0-9]+ products' "$PRE/log" || echo "warning: catalog did not load in the preflight (app still works, without store suggestions)"
rm -rf "$PRE"

# ---------------------------------------------------------------- 3. backup
say "3/7 backup → $BK"
mkdir -p "$BK"
cp -a "$SRV" "$BK/opt-shopping-server"
cp -a "$WEB" "$BK/var-www-shopping"
mkdir -p /root/attic
echo "$BK" > /root/attic/shopping-last-backup
du -sh "$BK"

# ---------------------------------------------------------------- 4. install
say "4/7 install new files"
SRV_OWN=$(stat -c %U:%G "$SRV/server.js")
WEB_OWN=$(stat -c %U:%G "$WEB/index.html")
cp "$APP/server/server.js" "$SRV/server.js"
mkdir -p "$SRV/data"
cp "$APP/server/data/catalog.json" "$SRV/data/catalog.json.new"
mv -f "$SRV/data/catalog.json.new" "$SRV/data/catalog.json"
chown "$SRV_OWN" "$SRV/server.js" "$SRV/data" "$SRV/data/catalog.json"
chmod 644 "$SRV/server.js" "$SRV/data/catalog.json"
chmod 755 "$SRV/data"
cp -r "$APP/web/." "$WEB/"
chown -R "$WEB_OWN" "$WEB"
find "$WEB" -type d -exec chmod 755 {} +
find "$WEB" -type f -exec chmod 644 {} +
# v3 writes db.json atomically (tmp + rename) and stores images in uploads/: the service user
# must be able to write to the folder itself, not only to db.json.
if [ "$SVC_USER" != root ]; then
  chown "$SVC_USER" "$SRV" "$SRV/db.json"
  if [ -d "$SRV/uploads" ]; then chown -R "$SVC_USER" "$SRV/uploads"; fi
fi

# ---------------------------------------------------------------- 5. restart
say "5/7 restart $SVC"
STARTED=$(date "+%Y-%m-%d %H:%M:%S")
systemctl restart "$SVC"
if ! wait_up "$PORT" || ! systemctl is-active --quiet "$SVC"; then
  journalctl -u "$SVC" -n 40 --no-pager || true
  echo "!! v3 did not come up — rolling back automatically (code + data from $BK)"
  bash "$HERE/rollback.sh" "$BK" --with-data
  exit 1
fi
sleep 2
journalctl -u "$SVC" -n 15 --no-pager

# ---------------------------------------------------------------- 6. verify
say "6/7 verify"
FAIL=0
check() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; FAIL=1; fi; }
# for lines the new process prints a moment after it starts (the catalog load takes ~1 s): retry up to 15 s
logcheck() { local i; for i in $(seq 1 15); do if journalctl -u "$SVC" --since "$STARTED" --no-pager | grep -qE "$2"; then echo "  ok   $1"; return; fi; sleep 1; done; echo "  FAIL $1"; FAIL=1; }
check "page is v3"                 "curl -fs http://127.0.0.1:$PORT/ | grep -q 'css/app.css'"
check "app.js served"              "curl -fsI http://127.0.0.1:$PORT/js/app.js | grep -q ' 200'"
check "classifier served"          "curl -fsI http://127.0.0.1:$PORT/js/categories.js | grep -q ' 200'"
SWV=$(grep -oE "shop-v[0-9.]+" "$APP/web/sw.js" | head -1)   # the version this checkout ships, never a hardcoded copy
check "service worker $SWV"         "curl -fs http://127.0.0.1:$PORT/sw.js | grep -q '$SWV'"
check "manifest served"            "curl -fsI http://127.0.0.1:$PORT/manifest.webmanifest | grep -q ' 200'"
logcheck "server log says v3"      'v3'
logcheck "catalog loaded"          'catalog: [0-9]+ products'
check "migration backup exists"    "[ -f $SRV/db.json.pre-v2 ]"
if [ -n "$DOMAIN" ]; then check "https through nginx"        "curl -fs https://$DOMAIN/ | grep -q 'css/app.css'"; fi
echo "$COMMIT" > "$SRV/.deployed"
echo "deployed commit: $COMMIT (written to $SRV/.deployed)"

# ---------------------------------------------------------------- 7. done
say "7/7 done"
echo "backup:   $BK"
echo "rollback: sudo bash $HERE/rollback.sh            (code only, keeps the data)"
if [ "$FAIL" = 0 ]; then echo "RESULT: OK"; else echo "RESULT: DEPLOYED WITH WARNINGS (see FAIL lines above)"; fi
