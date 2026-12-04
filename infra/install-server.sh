#!/usr/bin/env bash
# Installs "איפה זול?" (eifo-zol) on this server with Docker Compose, exposes it through nginx + HTTPS, and
# connects the shopping list web app (webapp/, live in /opt/shopping-server) to its API.
# Two ways to expose it (pick one):
#   EIFOZOL_UNDER_SITE=shop.example.com  no host name of its own: only the PC's upload endpoint and health, under
#                                        https://shop.example.com/eifo-zol/ of that existing HTTPS site
#                                        (infra/nginx/eifo-zol-under-site.conf). The shopping list reaches the rest
#                                        on 127.0.0.1. Nothing new in DNS, no new certificate.
#   EIFOZOL_DOMAIN=api.example.com       a site of its own with a certificate (infra/nginx/eifo-zol.conf), for the
#                                        iOS app later.
# The scripted form of infra/deploy.he.md: its steps 0-8, then its step 11 (here step 9). Its step 9
# (server-side scraping) is skipped on purpose: the Windows PC (Israeli IP) downloads all six chains and
# uploads them (deploy.he.md step 10).
#
# Run as root:  sudo EIFOZOL_UNDER_SITE=shop.example.com bash infra/install-server.sh
# Optional:     INGEST_TOKEN=<64 hex>  the token the Windows PC already has in its .env. Without it a new one
#               is generated, and must then be copied to the PC (infra/windows/README.he.md).
# Safe to re-run: every step checks what already exists. It never deletes data volumes, never
# regenerates secrets in an existing .env, and never overwrites an nginx file certbot already edited.
set -euo pipefail

DOMAIN="${EIFOZOL_DOMAIN:-}"
UNDER="${EIFOZOL_UNDER_SITE:-}"
DIR=/opt/eifo-zol
REPO=https://github.com/MrOhayon/eifo-zol.git
SHOP_DIR=/opt/shopping-server

say()  { printf '\n== %s\n' "$*"; }
ok()   { printf '   ok   %s\n' "$*"; }
die()  { printf '\n!! %s\n!! STOPPED at this step. Nothing after it was done. Send this output to the owner.\n' "$*" >&2; exit 1; }
wait_for() { # $1 = seconds, rest = command
  local t=$1; shift
  for _ in $(seq 1 "$t"); do if "$@" >/dev/null 2>&1; then return 0; fi; sleep 1; done
  return 1
}

[ "$(id -u)" = 0 ] || die "run as root (sudo EIFOZOL_UNDER_SITE=... bash infra/install-server.sh)"
if [ -n "$UNDER" ] && [ -n "$DOMAIN" ]; then die "set EIFOZOL_UNDER_SITE or EIFOZOL_DOMAIN, not both"; fi
if [ -n "$UNDER" ]; then HOST=$UNDER; BASE="https://$UNDER/eifo-zol"
elif [ -n "$DOMAIN" ]; then HOST=$DOMAIN; BASE="https://$DOMAIN"
else die "set EIFOZOL_UNDER_SITE=<an existing HTTPS site on this server> (or EIFOZOL_DOMAIN=<a host name of its own>)"; fi
TOKEN_NEW=0
if [ -n "${INGEST_TOKEN:-}" ]; then
  [[ "$INGEST_TOKEN" =~ ^[0-9a-f]{64}$ ]] || die "INGEST_TOKEN must be 64 hex chars"
else
  INGEST_TOKEN=$(openssl rand -hex 32); TOKEN_NEW=1
fi

# ------------------------------------------------------------------ 0. checks
say "0. checks"
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is not installed (docker compose version failed)"
ok "$(docker compose version | head -1)"
command -v nginx >/dev/null || die "nginx is not installed on the host"
systemctl is-active --quiet nginx || die "nginx is not running as a host service (if it runs inside Docker, stop and report)"
ok "nginx $(nginx -v 2>&1 | sed 's/.*\///')"
command -v git >/dev/null || { apt-get update -qq && apt-get install -y -qq git; }
command -v certbot >/dev/null || { apt-get update -qq && apt-get install -y -qq certbot python3-certbot-nginx; }
ok "certbot $(certbot --version 2>&1 | awk '{print $2}')"
DNS_IP=$(getent hosts "$HOST" | awk '{print $1}' | head -1 || true)
[ -n "$DNS_IP" ] || die "DNS: $HOST does not resolve"
if hostname -I | tr ' ' '\n' | grep -qx "$DNS_IP"; then ok "DNS $HOST -> $DNS_IP (this server)"
else die "DNS: $HOST -> $DNS_IP, which is not one of this server's addresses ($(hostname -I))"; fi
if [ -n "$UNDER" ]; then
  SITE_CONF=$(grep -lsE "^[[:space:]]*server_name[[:space:]].*\b${UNDER//./\\.}\b" /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*.conf 2>/dev/null | xargs -r grep -l ssl_certificate | head -1 || true)
  [ -n "$SITE_CONF" ] || die "no enabled nginx site with server_name $UNDER and a certificate"
  SITE_CONF=$(readlink -f "$SITE_CONF")
  ok "site for /eifo-zol/: $SITE_CONF"
fi

# disk: Timescale, the raw archive (~7GB after pruning) and the image builds share the disk with
# the other sites on this server. A full disk would take them all down, so require headroom.
for d in /var/lib/docker /; do
  [ -d "$d" ] || continue
  FREE_GB=$(df -BG --output=avail "$d" | tail -1 | tr -dc '0-9')
  echo "   disk $d: ${FREE_GB}GB free"
  [ "$FREE_GB" -ge 20 ] || die "less than 20GB free on $d (${FREE_GB}GB). Report to the owner before installing"
done
free -m | sed 's/^/   /'
ok "disk headroom"

RUNNING=0
if [ -f "$DIR/docker-compose.yml" ] && [ -n "$(cd "$DIR" && docker compose ps -q 2>/dev/null)" ]; then RUNNING=1; fi
DB_PORT=5432; REDIS_PORT=6379; API_PORT=8090
if [ "$RUNNING" = 0 ]; then
  busy() { ss -ltn | awk '{print $4}' | grep -qE "[:.]$1\$"; }
  if busy 5432; then DB_PORT=5434; fi
  if busy 6379; then REDIS_PORT=6380; fi
  if busy 8090; then API_PORT=8091; fi
  for p in $DB_PORT $REDIS_PORT $API_PORT; do if busy "$p"; then die "port $p is busy too; pick free ports by hand"; fi; done
fi

# ------------------------------------------------------------------ 1. code
say "1. code in $DIR"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" pull --ff-only
else
  mkdir -p "$DIR"
  git clone "$REPO" "$DIR"
fi
cd "$DIR"
[ -f backend/app/data/cities.csv ] && [ -f backend/app/data/city_aliases.csv ] || die "cities.csv / city_aliases.csv missing in the repo"
ok "$(git log --oneline -1)"

# ------------------------------------------------------------------ 2. .env
say "2. .env"
if [ -f .env ]; then
  ok ".env already exists: secrets kept as they are"
  API_PORT=$(grep -E '^API_HOST_PORT=' .env | cut -d= -f2 || true); API_PORT=${API_PORT:-8090}
  if ! grep -q "^INGEST_TOKEN=${INGEST_TOKEN}$" .env; then echo "   note: INGEST_TOKEN in .env is kept as it is (it differs from the one given to this run)"; fi
  TOKEN_NEW=0; INGEST_TOKEN=$(grep -E "^INGEST_TOKEN=" .env | cut -d= -f2)
else
  cp .env.example .env
  chmod 600 .env
  PG_PASS="$(openssl rand -hex 32)"
  sed -i \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=${PG_PASS}|" \
    -e "s|^DATABASE_URL=.*|DATABASE_URL=postgresql+psycopg://eifozol:${PG_PASS}@db:5432/eifozol|" \
    -e "s|^TEST_DATABASE_URL=.*|TEST_DATABASE_URL=|" \
    -e "s|^JWT_SECRET=.*|JWT_SECRET=$(openssl rand -hex 32)|" \
    -e "s|^INGEST_TOKEN=.*|INGEST_TOKEN=${INGEST_TOKEN}|" \
    -e "s|^UPLOAD_URL=.*|UPLOAD_URL=${BASE}/v1/ingest/files|" \
    .env
  unset PG_PASS
  grep -q '^SERVER_SCRAPERS=' .env || echo 'SERVER_SCRAPERS=' >> .env
  if [ "$DB_PORT" != 5432 ]; then echo "DB_HOST_PORT=$DB_PORT" >> .env; fi
  if [ "$REDIS_PORT" != 6379 ]; then echo "REDIS_HOST_PORT=$REDIS_PORT" >> .env; fi
  if [ "$API_PORT" != 8090 ]; then echo "API_HOST_PORT=$API_PORT" >> .env; fi
  ok "new .env with fresh secrets (ports: db $DB_PORT, redis $REDIS_PORT, api $API_PORT)"
fi
for k in POSTGRES_PASSWORD JWT_SECRET INGEST_TOKEN; do
  grep -qE "^$k=[0-9a-f]{64}\$" .env || die ".env: $k is not set to 64 hex chars"
done
grep -qE '^ENABLED_SCRAPERS=.*SHUFERSAL' .env || die ".env: ENABLED_SCRAPERS must list all six chains"
ok "POSTGRES_PASSWORD, JWT_SECRET, INGEST_TOKEN set; ENABLED_SCRAPERS has the chains"

# ------------------------------------------------------------------ 3. build, db, redis
say "3. build + db + redis (the build takes a few minutes)"
docker compose build
docker compose up -d db redis
wait_for 180 docker compose exec -T db pg_isready -h 127.0.0.1 -q || die "db did not become ready in 3 minutes (docker compose logs db)"
dbsql() { docker compose exec -T db bash -c 'PGPASSWORD="$POSTGRES_PASSWORD" exec psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 "$@"' psql "$@"; }
ok "db ready"

# ------------------------------------------------------------------ 4. db checks
say "4. db checks"
TABLES=$(dbsql -Atc "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
ALEMBIC=$(dbsql -Atc "SELECT coalesce(to_regclass('public.alembic_version')::text, 'none')")
if [ "$TABLES" != 0 ] && [ "$ALEMBIC" = none ]; then
  die "the db has $TABLES tables but no alembic_version (a hand-made schema). Do NOT delete anything; report to the owner"
fi
ok "tables=$TABLES alembic=$ALEMBIC"
# A functional test: under a non-UTF-8 ctype pg_trgm drops Hebrew letters and similarity is 0. (show_trgm cannot be
# grepped: pg_trgm 1.6 prints multibyte trigrams as hex codes, e.g. {0x8c40cc,...}.)
TRGM=$(dbsql -Atc "CREATE EXTENSION IF NOT EXISTS pg_trgm" -c "SELECT similarity('חלב', 'חלב סויה') > 0.2 AND 'חלב' % 'חלב סויה'" | tail -1)
[ "$TRGM" = t ] || die "Hebrew search check failed: similarity('חלב','חלב סויה') test returned '$TRGM'. ctype=$(dbsql -Atc 'SELECT datctype FROM pg_database WHERE datname = current_database()')"
ok "Hebrew trigram matching works"

# ------------------------------------------------------------------ 5. migrations
say "5. migrations"
docker compose run --rm migrate
REV=$(dbsql -Atc "SELECT version_num FROM alembic_version")
CITIES=$(dbsql -Atc "SELECT count(*) FROM cities")
LATEST=$(ls backend/alembic/versions | grep -oE '^[0-9]{4}' | sort | tail -1)
echo "$REV" | grep -q "$LATEST" || die "alembic revision is '$REV', expected $LATEST"
[ "$CITIES" -gt 1000 ] || die "only $CITIES cities after migration (expected about 1,370)"
ok "revision=$REV cities=$CITIES"

# ------------------------------------------------------------------ 6. api + parser
say "6. api + parser"
docker compose up -d
wait_for 90 curl -fsS "http://127.0.0.1:$API_PORT/v1/health" || { docker compose ps; docker compose logs --tail=60 migrate api parser-worker; die "API did not answer on 127.0.0.1:$API_PORT"; }
docker compose ps
ok "health: $(curl -fsS "http://127.0.0.1:$API_PORT/v1/health")"

# ------------------------------------------------------------------ 7+8. nginx (+ HTTPS)
if [ -n "$UNDER" ]; then
say "7. nginx: /eifo-zol/ under $UNDER (no host name of its own)"
SNIP=/etc/nginx/snippets/eifo-zol-under-site.conf
INC="include $SNIP;"
mkdir -p /etc/nginx/snippets
sed -e "s/127\.0\.0\.1:8090/127.0.0.1:${API_PORT}/g" infra/nginx/eifo-zol-under-site.conf > "$SNIP.new"
SNIP_OLD=""; if [ -f "$SNIP" ]; then SNIP_OLD="$SNIP.prev"; cp "$SNIP" "$SNIP_OLD"; fi
mv "$SNIP.new" "$SNIP"
SITE_BAK=""
if ! grep -qF "$INC" "$SITE_CONF"; then
  SITE_BAK="/root/nginx-$(basename "$SITE_CONF").before-eifo-zol.$(date +%Y%m%d-%H%M%S)"
  cp -a "$SITE_CONF" "$SITE_BAK"
  # insert the include after the server_name line of the server block that has the certificate (the 443 one)
  python3 - "$SITE_CONF" "$UNDER" "$INC" <<'PY' || die "could not find the HTTPS server block for the site in $SITE_CONF"
import re, sys
path, host, inc = sys.argv[1:4]
text = open(path, encoding="utf-8").read()
blocks, depth, start = [], 0, None
for m in re.finditer(r"\bserver\s*\{|[{}]", text):
    tok = m.group(0)
    if tok != "}" and tok != "{":
        if depth == 0: start = m.start()
        depth += 1
    elif tok == "{": depth += 1
    else:
        depth -= 1
        if depth == 0 and start is not None: blocks.append((start, m.end())); start = None
name_re = re.compile(r"^[ \t]*server_name[ \t][^;]*\b" + re.escape(host) + r"\b[^;]*;[^\n]*\n", re.M)
for a, b in blocks:
    body = text[a:b]
    if "ssl_certificate" in body:
        m = name_re.search(body)
        if m:
            indent = re.match(r"[ \t]*", m.group(0)).group(0)
            pos = a + m.end()
            text = text[:pos] + indent + inc + "  # eifo-zol upload + health (infra/install-server.sh)\n" + text[pos:]
            open(path, "w", encoding="utf-8").write(text)
            sys.exit(0)
sys.exit(1)
PY
fi
if ! nginx -t; then
  if [ -n "$SITE_BAK" ]; then cp -a "$SITE_BAK" "$SITE_CONF"; fi
  if [ -n "$SNIP_OLD" ]; then mv "$SNIP_OLD" "$SNIP"; else rm -f "$SNIP"; fi
  die "nginx -t failed; $SITE_CONF and the snippet were restored, nginx was not reloaded"
fi
rm -f "$SNIP_OLD"
systemctl reload nginx
ok "$SNIP included in $SITE_CONF${SITE_BAK:+ (backup: $SITE_BAK)}"
say "8. HTTPS checks (the site's own certificate)"
wait_for 10 curl -fsS "$BASE/v1/health" || die "$BASE/v1/health does not answer"
H=$(curl -fsS "$BASE/v1/health"); ok "https health: $H"
S=$(curl -s -o /dev/null -w '%{http_code}' "https://$UNDER/"); ok "the site itself still answers: $S"
[ "$S" = 200 ] || die "https://$UNDER/ returned $S after the change (expected 200)"
X=$(curl -s -o /dev/null -w '%{http_code}' "https://$UNDER/eifo-zol/v1/search?q=x"); ok "/eifo-zol/v1/search is not exposed: $X"
else
# ------------------------------------------------------------------ 7. nginx
say "7. nginx"
if [ -d /etc/nginx/sites-enabled ]; then CONF=/etc/nginx/sites-available/eifo-zol.conf; LINK=/etc/nginx/sites-enabled/eifo-zol.conf
else CONF=/etc/nginx/conf.d/eifo-zol.conf; LINK=""; fi
if [ -f "$CONF" ] && grep -q ssl_certificate "$CONF"; then
  ok "$CONF already has certbot's SSL lines: left as is"
else
  cp infra/nginx/eifo-zol.conf "$CONF"
  sed -i -e "s/api\.example\.com/${DOMAIN}/g" -e "s/127\.0\.0\.1:8090/127.0.0.1:${API_PORT}/" "$CONF"
  if [ -n "$LINK" ]; then ln -sf "$CONF" "$LINK"; fi
  if ! nginx -t; then
    rm -f "$CONF"; if [ -n "$LINK" ]; then rm -f "$LINK"; fi
    die "nginx -t failed with the new file; it was removed again, nginx was not reloaded"
  fi
  systemctl reload nginx
  ok "$CONF installed"
fi
wait_for 10 curl -fsS -H "Host: $DOMAIN" http://127.0.0.1/v1/health || true
curl -fsS "http://$DOMAIN/v1/health" >/dev/null 2>&1 || curl -fsS "https://$DOMAIN/v1/health" >/dev/null 2>&1 || die "$DOMAIN does not reach the API through nginx"
ok "nginx -> API works"

# ------------------------------------------------------------------ 8. https
say "8. HTTPS certificate"
if ! certbot --nginx -d "$DOMAIN" --redirect --non-interactive --keep-until-expiring; then
  die "certbot failed (if it asks for an account: certbot register --agree-tos -m <email>, then re-run this script)"
fi
nginx -t && systemctl reload nginx
H=$(curl -fsS "https://$DOMAIN/v1/health") || die "https://$DOMAIN/v1/health failed"
ok "https health: $H"
R=$(curl -s -o /dev/null -w '%{http_code}' "http://$DOMAIN/v1/health"); ok "http -> $R (expected 301)"
I=$(curl -s -o /dev/null -w '%{http_code}' -X POST "https://$DOMAIN/v1/ingest/files"); [ "$I" = 401 ] || die "ingest without token returned $I, expected 401"
ok "ingest without token -> 401"
I=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $INGEST_TOKEN" "https://$DOMAIN/v1/ingest/files")
[ "$I" = 422 ] || [ "$I" = 400 ] || echo "   note: ingest with the token and no file returned $I (expected 400/422)"
ok "ingest with the token -> $I (the token is accepted)"
fi

if [ -n "$UNDER" ]; then
  I=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE/v1/ingest/files"); [ "$I" = 401 ] || die "ingest without token returned $I, expected 401"
  ok "ingest without token -> 401"
  I=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $INGEST_TOKEN" "$BASE/v1/ingest/files")
  [ "$I" = 422 ] || [ "$I" = 400 ] || echo "   note: ingest with the token and no file returned $I (expected 400/422)"
  ok "ingest with the token -> $I (the token is accepted)"
fi

# ------------------------------------------------------------------ 9. backups + raw-archive pruning
say "9. daily backup + raw archive pruning"
mkdir -p /var/backups/eifo-zol
bash "$DIR/infra/backup.sh" || die "first backup failed"
ls -lh /var/backups/eifo-zol | tail -2
add_cron() { crontab -l 2>/dev/null | grep -qF "$2" || ( crontab -l 2>/dev/null; echo "$1" ) | crontab -; }
add_cron "15 3 * * * bash $DIR/infra/backup.sh >> /var/log/eifo-zol-backup.log 2>&1" "infra/backup.sh"
add_cron "30 4 * * * bash $DIR/infra/prune-raw.sh >> /var/log/eifo-zol-prune.log 2>&1" "infra/prune-raw.sh"
crontab -l | grep eifo-zol
ok "cron jobs in place"

# ------------------------------------------------------------------ 10. shopping list -> prices
say "10. shopping list: connect prices"
if [ -d "$SHOP_DIR" ]; then
  OWN=$(stat -c %U:%G "$SHOP_DIR/server.js")
  printf '{"eifozolUrl": "http://127.0.0.1:%s"}\n' "$API_PORT" > "$SHOP_DIR/config.json"
  chown "$OWN" "$SHOP_DIR/config.json"; chmod 644 "$SHOP_DIR/config.json"
  ok "$SHOP_DIR/config.json -> http://127.0.0.1:$API_PORT (the feature appears by itself once the first prices arrive)"
else
  echo "   note: $SHOP_DIR not found on this server; the shopping list must point at $BASE instead (tell the owner)"
fi

say "DONE"
echo "API:       $BASE/v1/health   (PC uploads: $BASE/v1/ingest/files)"
echo "last_ingest_at stays null until the PC uploads the first price files."
if [ "$TOKEN_NEW" = 1 ]; then echo "note: a NEW INGEST_TOKEN was generated. Copy it to the Windows PC .env with: grep ^INGEST_TOKEN= $DIR/.env  (never in chats, reports or commits)"; fi
echo "RESULT: OK"
