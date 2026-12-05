# התקנת איפה זול? על השרת

> **גרסה אוטומטית:** `sudo EIFOZOL_UNDER_SITE=shop.example.com bash infra/install-server.sh` מריץ את שלבים 0–8 ו-11 עם כל הבדיקות, ומחבר את רשימת הקניות (`webapp/`) ל-API.
> בלי דומיין נפרד: רק נקודת ההעלאה של המחשב וה-health נחשפות, תחת `https://shop.example.com/eifo-zol/` של אתר קיים (`infra/nginx/eifo-zol-under-site.conf`), ורשימת הקניות מגיעה לשאר דרך `127.0.0.1`. אם רוצים דומיין משלו (לאפליקציית ה-iOS בהמשך): `EIFOZOL_DOMAIN=api.example.com` במקום, ואז שלבים 7–8 למטה.

את כל הפקודות כאן מריצים על השרת, לפי הסדר. כל שלב נגמר בבדיקה, ולא ממשיכים לשלב הבא לפני שהבדיקה עברה.

נתונים קבועים:
- הדומיין: `api.example.com`. ה-DNS של `*.example.com` כבר מפנה לשרת.
- תיקיית ההתקנה: `/opt/eifo-zol`
- ה-API מאזין רק על `127.0.0.1:8090`, ו-nginx מפנה אליו.
- ufw פותח רק את 22, 80 ו-443, ואין צורך לפתוח עוד פורט. Docker מפרסם את כל הפורטים על `127.0.0.1` בלבד, כך שאי אפשר להגיע אליהם מבחוץ.

> אם המשתמש שלך לא בקבוצה `docker`, הוסף `sudo` לפני כל פקודת `docker`.

---

## 0. בדיקות מוקדמות
```bash
docker compose version            # צריך Docker Compose v2
nginx -v                          # nginx שרץ ישירות על השרת (לא בתוך Docker)
certbot --version || sudo apt-get install -y certbot python3-certbot-nginx
getent hosts api.example.com   # צריך להחזיר את ה-IP של השרת
ss -ltn | grep -E ':(5432|6379|8090)\s' || echo "ports free"
```
- אם אחד הפורטים 5432, 6379 או 8090 כבר תפוס על השרת (למשל Postgres של פרויקט אחר), תוסיף בשלב 2 ל-`.env` שורה כמו `DB_HOST_PORT=5434`, `REDIS_HOST_PORT=6380` או `API_HOST_PORT=8091`.
- אם שינית את `API_HOST_PORT`, תשנה גם את `server 127.0.0.1:8090` בקובץ ה-nginx בשלב 7.
- אם nginx אצלך רץ בתוך Docker ולא ישירות על השרת, תעצור ותגיד לי.

## 1. הורדת הקוד
```bash
sudo mkdir -p /opt/eifo-zol && sudo chown "$USER": /opt/eifo-zol
git clone https://github.com/MrOhayon/eifo-zol.git /opt/eifo-zol
cd /opt/eifo-zol
ls -l backend/app/data/cities.csv backend/app/data/city_aliases.csv
```
**בדיקה:** שני הקבצים קיימים. אם אחד מהם חסר, המיגרציה 0002 תיכשל. במקרה כזה תעצור ותגיד לי: זו בעיה ב-`.gitignore`, לא בשרת.

## 2. קובץ ‎`.env`‎ עם סודות חדשים
```bash
cd /opt/eifo-zol
cp .env.example .env
chmod 600 .env
PG_PASS="$(openssl rand -hex 32)"
sed -i \
  -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=${PG_PASS}|" \
  -e "s|^DATABASE_URL=.*|DATABASE_URL=postgresql+psycopg://eifozol:${PG_PASS}@db:5432/eifozol|" \
  -e "s|^TEST_DATABASE_URL=.*|TEST_DATABASE_URL=|" \
  -e "s|^JWT_SECRET=.*|JWT_SECRET=$(openssl rand -hex 32)|" \
  -e "s|^INGEST_TOKEN=.*|INGEST_TOKEN=$(openssl rand -hex 32)|" \
  .env
unset PG_PASS
grep -q '^SERVER_SCRAPERS=' .env || echo 'SERVER_SCRAPERS=' >> .env
grep -E '^(POSTGRES_USER|POSTGRES_DB|POSTGRES_PASSWORD|JWT_SECRET|INGEST_TOKEN|ENABLED_SCRAPERS|SERVER_SCRAPERS)=' .env \
  | sed -E 's/=[0-9a-f]{64}$/=<64 hex chars>/'
```
**בדיקה:** `POSTGRES_PASSWORD`, `JWT_SECRET` ו-`INGEST_TOKEN` מוצגים כ-`<64 hex chars>`. `ENABLED_SCRAPERS` מכיל את כל שש הרשתות.

הסבר:
- `openssl rand -hex 32` מייצר אותיות ומספרים בלבד. base64 לא מתאים כאן: התווים `/`, `+` ו-`=` שבו שוברים את ה-URL של ה-DB.
- docker compose בונה את `DATABASE_URL` לקונטיינרים בעצמו, מתוך `POSTGRES_USER`, `POSTGRES_PASSWORD` ו-`POSTGRES_DB`. לכן הסיסמה האמיתית היא זו שב-`POSTGRES_PASSWORD`.
- בשרת `ENABLED_SCRAPERS` נשאר עם **כל** הרשתות, כי ה-API מקבל העלאות רק לרשתות שברשימה הזו. את הרשתות שהשרת עצמו מוריד קובע `SERVER_SCRAPERS`, וממלאים אותו בשלב 9.
- את `INGEST_TOKEN` תעתיק בשלב 10 ל-`.env` במחשב Windows: `grep ^INGEST_TOKEN= .env`.
- שינוי של `JWT_SECRET` אחר כך מנתק את כל המכשירים, והם יירשמו מחדש אוטומטית.
- `PRICE_HEARTBEAT_DAYS=0` (ברירת המחדל) שומר שורת מחיר רק כשהמחיר משתנה, לפי ההחלטה הנעולה. המשימה היומית `prune_prices` (מיגרציה 0005) מוחקת היסטוריה בת יותר מ-13 חודשים, אבל משאירה תמיד את המחיר שבתוקף לכל מוצר בכל סניף. לכן מוצר שמחירו לא השתנה שנה לא נעלם. אין צורך לשנות את הערך הזה.

## 3. בנייה והפעלת DB ו-Redis
```bash
cd /opt/eifo-zol
docker compose build
docker compose up -d db redis
until docker compose exec -T db pg_isready -h 127.0.0.1 -q; do sleep 2; done; docker compose ps
```
**בדיקה:** `db` ו-`redis` מסומנים `healthy`.

הבדיקה עוברת דרך TCP (`-h 127.0.0.1`) בכוונה. בהפעלה הראשונה ה-image מריץ שרת זמני שמאזין רק על socket, בזמן שסקריפטי האתחול רצים. בדיקה בלי `-h` הייתה עוברת כבר אז, והמיגרציה הייתה נכשלת על `connection refused`.

מכאן והלאה משתמשים בפונקציה הבאה כדי להריץ SQL. היא מתחברת עם הסיסמה מתוך הקונטיינר עצמו. בכל חלון טרמינל חדש מגדירים אותה מחדש:
```bash
dbsql() { docker compose exec -T db bash -c 'PGPASSWORD="$POSTGRES_PASSWORD" exec psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 "$@"' psql "$@"; }
```

## 4. בדיקת ה-DB לפני המיגרציה
```bash
dbsql -Atc "SELECT 'tables=' || count(*) FROM pg_tables WHERE schemaname = 'public'" \
      -c "SELECT 'alembic=' || coalesce(to_regclass('public.alembic_version')::text, 'none')"
```
- **`tables=0` ו-`alembic=none`:** DB חדש, ממשיכים.
- **`tables` גדול מ-0 ו-`alembic=none`:** הסכמה נוצרה פעם ידנית מ-`db/schema.sql`, והיא תתנגש במיגרציות. אם אין שם נתונים אמיתיים, מוחקים ויוצרים מחדש:
  ```bash
  docker compose down && docker volume rm eifo-zol_dbdata && docker compose up -d db redis
  ```
- **שגיאת `password authentication failed`:** ה-volume של ה-DB נוצר בעבר עם סיסמה אחרת. Postgres קורא את `POSTGRES_PASSWORD` רק כשה-volume ריק. אם אין בו נתונים אמיתיים, מוחקים אותו עם אותה פקודה.

בדיקת חיפוש בעברית. אם הבדיקה הזו נכשלת, החיפוש באפליקציה לא יעבוד:
```bash
dbsql -c "SELECT datctype FROM pg_database WHERE datname = current_database()" -c "CREATE EXTENSION IF NOT EXISTS pg_trgm" -c "SELECT similarity('חלב', 'חלב סויה') > 0.2 AND 'חלב' % 'חלב סויה'"
```
**בדיקה:** השורה האחרונה מחזירה `t`. אם חוזר `f`, תעצור לפני שטוענים נתונים ותשלח לי את הפלט של השורה הראשונה (ה-ctype של בסיס הנתונים). התיקון דורש ליצור את ה-volume מחדש עם locale אחר, ועדיף לעשות את זה כשהוא עוד ריק. (את `show_trgm` אי אפשר לקרוא בעין: pg_trgm 1.6 מציג טריגרמים בעברית כקודי hex.)

## 5. מיגרציות
```bash
docker compose run --rm migrate
dbsql -Atc "SELECT 'revision=' || version_num FROM alembic_version" -c "SELECT 'cities=' || count(*) FROM cities"
```
**בדיקה:**
- `revision` הוא המספר הגבוה ביותר ב-`backend/alembic/versions/`.
- `cities` בסביבות 1,370.

אין צורך להריץ את השלב הזה שוב בעדכונים: `docker compose up -d` מריץ את `migrate` לפני ה-API בכל פעם.

## 6. הפעלת ה-API וה-parser
```bash
docker compose up -d
docker compose ps
curl -fsS http://127.0.0.1:8090/v1/health; echo
```
**בדיקה:**
- `migrate` מופיע כ-`exited (0)`.
- `api` הוא `healthy` (זה לוקח עד חצי דקה), ו-`parser-worker` הוא `running`.
- ה-curl מחזיר `{"status":"ok","db":true,"last_ingest_at":null}`.

אם משהו נכשל, הלוגים נמצאים כאן:
```bash
docker compose logs --tail=100 migrate api parser-worker
```

## 7. nginx
```bash
sudo cp /opt/eifo-zol/infra/nginx/eifo-zol.conf /etc/nginx/sites-available/eifo-zol.conf
sudo ln -sf /etc/nginx/sites-available/eifo-zol.conf /etc/nginx/sites-enabled/eifo-zol.conf
sudo nginx -t && sudo systemctl reload nginx
curl -fsS http://api.example.com/v1/health; echo
```
**בדיקה:** `nginx -t` מסתיים ב-`test is successful`, וה-curl מחזיר את אותו JSON כמו בשלב 6.

הערות:
- אם אין אצלך תיקייה `/etc/nginx/sites-enabled` (בדיקה: `ls -d /etc/nginx/sites-enabled /etc/nginx/conf.d`), מעתיקים במקום זה ל-`/etc/nginx/conf.d/eifo-zol.conf` ומדלגים על ה-`ln`.
- אם יש לך בלוק nginx כללי ל-`*.example.com` (למשל לטיוטות של לקוחות), הוא לא מפריע. ב-nginx שם מלא ומדויק גובר על wildcard ועל regex.

## 8. תעודת HTTPS
```bash
sudo certbot --nginx -d api.example.com --redirect
curl -fsS https://api.example.com/v1/health; echo
curl -sI http://api.example.com/v1/health | head -1
curl -s -o /dev/null -w 'ingest without token: %{http_code}\n' -X POST https://api.example.com/v1/ingest/files
sudo certbot renew --dry-run
```
**בדיקה:**
- ה-HTTPS מחזיר את ה-JSON.
- ה-HTTP מחזיר `301`.
- ingest בלי טוקן מחזיר `401`.
- ה-dry-run מסתיים בהצלחה.

certbot מוסיף את ה-443, את התעודה ואת ההפניה ל-HTTPS לתוך `/etc/nginx/sites-available/eifo-zol.conf`. לכן העתקה פשוטה של הקובץ מהריפו מוחקת את שורות ה-SSL.

**כשהקובץ בריפו משתנה** (למשל אחרי `git pull` בשלב 12), מעתיקים אותו ומחזירים את שורות ה-SSL עם התעודה הקיימת. `--keep-until-expiring` מתקין מחדש את אותה תעודה בלי להנפיק חדשה:
```bash
sudo cp /etc/nginx/sites-available/eifo-zol.conf /etc/nginx/sites-available/eifo-zol.conf.bak
sudo cp /opt/eifo-zol/infra/nginx/eifo-zol.conf /etc/nginx/sites-available/eifo-zol.conf
sudo certbot --nginx -d api.example.com --redirect --keep-until-expiring
sudo nginx -t && sudo systemctl reload nginx
curl -fsS https://api.example.com/v1/health; echo
```
אם `nginx -t` נכשל, מחזירים את הגיבוי (`sudo cp /etc/nginx/sites-available/eifo-zol.conf.bak /etc/nginx/sites-available/eifo-zol.conf && sudo systemctl reload nginx`) ושולחים לי את השגיאה.

מה הקובץ מגביל:
- גוף בקשה עד 1MB בכל ה-API. רק `/v1/ingest/files` מקבל עד 200MB.
- קצב לכל IP: `/v1/auth/device` עד 10 בדקה (עם burst של 20, כי ברשתות סלולר הרבה טלפונים יוצאים מאותו IP), סל קניות עד 2 בשנייה (burst של 10), ושאר ה-API עד 20 בשנייה (burst של 60). מעבר לזה חוזר `429`.
- ב-ingest אין הגבלת קצב, רק עד 8 העלאות במקביל מאותו IP. אם תעלה את `SCRAPER_UPLOAD_CONCURRENCY` במחשב מעל 8, צריך להעלות גם את `limit_conn eifozol_ingest_conn 8`.

## 9. אילו רשתות עונות מהשרת
השרת נמצא מחוץ לישראל, וחלק מהפורטלים חוסמים IP זר. בודקים כל רשת:
```bash
probe() { local name="$1"; shift; local n; n=$("$@" 2>/dev/null | grep -Eo '(Price|Promo|Stores)(Full)?[0-9]{13}' | wc -l); echo "$name: $n"; }
probe SHUFERSAL                 curl -sS --max-time 30 https://prices.shufersal.co.il/
probe YAYNO_BITAN_AND_CARREFOUR curl -sS --max-time 30 https://prices.carrefour.co.il/
probe VICTORY_NEW_SOURCE        curl -sS --max-time 30 'https://laibcatalog.co.il/webapi/api/getfiles?edi=7290696200003'
probe MAHSANI_ASHUK_NEW_SOURCE  curl -sS --max-time 30 'https://laibcatalog.co.il/webapi/api/getfiles?edi=7290661400001'
```
רמי לוי ויוחננוף נמצאים על FTPS. בדיקה עם curl נכשלת שם תמיד, כי שם השרת בתעודה לא תואם לכתובת. לכן הבדיקה רצה מתוך ה-image של האפליקציה, דרך `_open_ftp_tls` של הספרייה עצמה. זו אותה פונקציה שהסקרייפר פותח איתה את החיבור, כולל `trust_server_pasv_ipv4_address`, כי חלק מהשרתים מפרסמים כתובת פרטית למצב passive. כמו הספרייה, היא לא בודקת את התעודה:
```bash
for user in RamiLevi:RAMI_LEVY yohananof:YOHANANOF; do
  docker run --rm eifozol-app:latest python -c "import sys; from il_supermarket_scarper.utils.network.connection import _open_ftp_tls; f = _open_ftp_tls('url.retail.publishedprices.co.il', sys.argv[1], '', 60); n = len(f.nlst()); f.quit(); print(sys.argv[2] + ': ' + str(n))" "${user%%:*}" "${user##*:}" 2>&1 | tail -1
done
```
**איך קוראים את התוצאה:**
- מספר גדול מ-0: הרשת עונה מהשרת.
- `0`, `timed out`, `Connection refused` או `403`: הרשת חסומה מהשרת, והמחשב בבית יוריד אותה.

ממלאים את `SERVER_SCRAPERS` ברשתות שענו, ומפעילים את הסקרייפר בשרת (הדוגמה ל-SHUFERSAL ו-VICTORY_NEW_SOURCE):
```bash
cd /opt/eifo-zol
sed -i 's|^SERVER_SCRAPERS=.*|SERVER_SCRAPERS=SHUFERSAL,VICTORY_NEW_SOURCE|' .env
docker compose --profile scraper up -d
docker compose logs -f --tail=50 scraper parser-worker     # Ctrl+C ליציאה
```
- אם אף רשת לא ענתה, משאירים את `SERVER_SCRAPERS` ריק, ולא מפעילים את הפרופיל `scraper`.
- הרשתות שלא ענו מהשרת נכנסות ל-`ENABLED_SCRAPERS` במחשב Windows (שלב 10).

## 10. המחשב בבית (IP ישראלי) מעלה לשרת
ההוראות המלאות להתקנה ולתזמון כל שעה ב-Task Scheduler נמצאות ב-`infra/windows/README.he.md`. ב-`.env` של המחשב (לא בשרת) מגדירים:
```
SCRAPER_SINK=upload
UPLOAD_URL=https://api.example.com/v1/ingest/files
INGEST_TOKEN=<הערך מ-grep ^INGEST_TOKEN= .env בשרת>
ENABLED_SCRAPERS=<הרשתות שלא ענו מהשרת בשלב 9>
```
**בדיקה בשרת**, אחרי ההרצה הראשונה של המחשב:
```bash
dbsql -c "SELECT chain_slug, kind, status, count(*) FROM ingested_files GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"
docker compose exec -T redis redis-cli llen ingest:queue
curl -fsS https://api.example.com/v1/health; echo
```
**התוצאה הצפויה:**
- סטטוסים `done` לכל רשת.
- התור מתרוקן לאט עד 0.
- `last_ingest_at` כבר לא `null`.

## 11. גיבוי יומי
```bash
sudo mkdir -p /var/backups/eifo-zol
sudo bash /opt/eifo-zol/infra/backup.sh          # הרצה ראשונה ידנית
ls -lh /var/backups/eifo-zol
( sudo crontab -l 2>/dev/null; echo '15 3 * * * bash /opt/eifo-zol/infra/backup.sh >> /var/log/eifo-zol-backup.log 2>&1' ) | sudo crontab -
sudo crontab -l | grep eifo-zol
```
- כל גיבוי נשמר כקובץ `eifozol-YYYY-MM-DD_HHMMSS.dump`, ונבדק עם `pg_restore --list` לפני שהוא נשמר.
- הסקריפט מוחק גיבויים בני יותר מ-14 יום. לשינוי: `RETENTION_DAYS=30` לפני הפקודה בשורת ה-cron.
- תיקיית יעד אחרת מגדירים עם `BACKUP_DIR=...`.

### ניקוי ארכיון הקבצים הגולמיים
כל קובץ שמגיע לשרת (מהמחשב בבית או מהסקרייפר בשרת) נשמר ב-volume `eifo-zol_rawdata`, ושום דבר לא מוחק אותו. ה-volume יושב על אותו דיסק כמו ה-DB, וכשהדיסק מתמלא גם Postgres נופל. לפי קבצי הדוגמה, זוג PriceFull ו-PromoFull לכל סניף ביום הוא בערך 0.5GB ביום בדחיסה לשש הרשתות (שופרסל לבדה כ-165MB). הנתונים שהאפליקציה צריכה נמצאים ב-DB. הקבצים הגולמיים נחוצים רק לעיבוד מחדש.
```bash
sudo DRY_RUN=1 bash /opt/eifo-zol/infra/prune-raw.sh        # מה יימחק, בלי למחוק
sudo bash /opt/eifo-zol/infra/prune-raw.sh                  # הרצה ראשונה ידנית
( sudo crontab -l 2>/dev/null; echo '30 4 * * * bash /opt/eifo-zol/infra/prune-raw.sh >> /var/log/eifo-zol-prune.log 2>&1' ) | sudo crontab -
sudo crontab -l | grep prune-raw
```
- הסקריפט מוחק קבצים שנכנסו לארכיון לפני יותר מ-14 יום (כ-7GB נשארים). לשינוי: `KEEP_DAYS=30` לפני הפקודה בשורת ה-cron.
- הגיל נמדד לפי זמן הכניסה לארכיון, לא לפי תיקיית התאריך. לכן קובץ ישן שהועלה באיחור לא יימחק לפני שה-parser טוען אותו.
- התיקייה `_state` (מה הסקרייפר בשרת כבר הוריד והעלה) לא נמחקת אף פעם.

### שחזור מגיבוי
**השחזור מוחק את ה-DB הנוכחי.**
```bash
cd /opt/eifo-zol
DUMP=/var/backups/eifo-zol/eifozol-YYYY-MM-DD_HHMMSS.dump     # הקובץ שרוצים
docker compose --profile scraper stop api parser-worker scraper
docker compose exec -T db bash -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -h 127.0.0.1 -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS \"$POSTGRES_DB\" WITH (FORCE)" -c "CREATE DATABASE \"$POSTGRES_DB\""'
dbsql -c "CREATE EXTENSION IF NOT EXISTS timescaledb" -c "SELECT timescaledb_pre_restore()"
docker compose exec -T db bash -c 'PGPASSWORD="$POSTGRES_PASSWORD" exec pg_restore -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner' < "$DUMP"
dbsql -c "SELECT timescaledb_post_restore()" -Atc "SELECT 'revision=' || version_num FROM alembic_version"
docker compose up -d          # אם הסקרייפר פעיל בשרת: docker compose --profile scraper up -d
```

## 12. עדכון גרסה
```bash
cd /opt/eifo-zol
git pull
docker compose build
docker compose up -d                       # אם הסקרייפר פעיל בשרת: docker compose --profile scraper up -d
docker compose ps && curl -fsS http://127.0.0.1:8090/v1/health; echo
```
המיגרציות רצות לבד, לפני שה-API עולה.

אם `git pull` שינה את `infra/nginx/eifo-zol.conf` (בדיקה: `git diff --stat HEAD@{1} -- infra/nginx`), מעבירים אותו לשרת לפי ההוראות שבסוף שלב 8.

### עדכון שדורש טעינה מחדש של הנתונים
יש עדכונים שמשנים את האופן שבו ה-parser שומר מוצרים (שמות מאוחדים, העמודה `alt_names`, קודי PLU של הרשת, קוד הסניף מתוך שם הקובץ). המיגרציה רצה לבד בשלב 12, אבל הנתונים שכבר נמצאים ב-DB לא מתעדכנים מעצמם. העדכון שמוסיף את `scraper/tools/reload_latest.py` הוא עדכון כזה.

מריצים את הפקודות אחרי שלב 12, לפי הסדר. כל כלי מריצים קודם בלי `--apply`, שזו ריצה יבשה שרק מדפיסה, ורק אחר כך עם `--apply`:
```bash
cd /opt/eifo-zol
docker compose --profile scraper stop parser-worker scraper   # הקבצים החדשים מחכים בתור ב-Redis ובארכיון
docker compose run --rm parser-worker python -m scraper.tools.fix_store_codes
docker compose run --rm parser-worker python -m scraper.tools.fix_store_codes --apply
docker compose run --rm parser-worker python -m scraper.tools.rekey_chain_plu
docker compose run --rm parser-worker python -m scraper.tools.rekey_chain_plu --apply
docker compose run --rm parser-worker python -m scraper.tools.reload_latest
docker compose run --rm parser-worker python -m scraper.tools.reload_latest --apply
docker compose up -d                       # אם הסקרייפר פעיל בשרת: docker compose --profile scraper up -d
docker compose ps && curl -fsS http://127.0.0.1:8090/v1/health; echo
```
**בדיקה:**
- אם `fix_store_codes` או `rekey_chain_plu` כותבים בריצה היבשה ש-`no ...` (אין מה לתקן), מדלגים על ה-`--apply` שלהם.
- הריצה היבשה של `reload_latest` מדפיסה שורה לכל רשת עם מספר הקבצים מסוג Stores, ‏PriceFull ו-PromoFull. מספר ה-PriceFull צריך להיות קרוב למספר הסניפים של הרשת.
- `reload_latest --apply` טוען מחדש, לכל סניף, את ה-PriceFull וה-PromoFull האחרונים מהארכיון (ברירת מחדל: היומיים האחרונים). זה יכול לקחת עד כשעה. בסוף הוא מדפיס שורה לכל רשת עם מספר הקבצים לפי סטטוס. מספר גבוה של `stale price records` הוא תקין: המחירים כבר מעודכנים, ורק המוצרים נכתבים מחדש.
- אם בסוף מופיעות שורות `failed`, מריצים שוב את `reload_latest --apply`. אפשר להריץ אותו שוב בבטחה.

## 13. תחזוקה ופקודות שימושיות
```bash
docker compose logs -f --tail=100 api                  # לוג ה-API
docker compose logs -f --tail=100 parser-worker        # לוג הפרסור
docker compose exec -T redis redis-cli llen ingest:queue
dbsql -c "SELECT status, count(*) FROM ingested_files GROUP BY 1"
dbsql -c "SELECT file_name, error FROM ingested_files WHERE status = 'failed' ORDER BY received_at DESC LIMIT 20"
# רענון ידני של current_prices ו-yearly_min (ה-parser מרענן אותם אחרי כל קובץ)
docker compose exec -T db bash -c 'PGPASSWORD="$POSTGRES_PASSWORD" exec psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -f -' < infra/refresh-views.sql
```
ארכיון הקבצים הגולמיים נמצא ב-volume `eifo-zol_rawdata`, ו-`infra/prune-raw.sh` מנקה אותו כל לילה (שלב 11). הגודל שלו נבדק עם:
```bash
docker run --rm -v eifo-zol_rawdata:/d alpine du -sh /d
```
