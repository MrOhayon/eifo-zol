# איפה זול? — גרסת web application: רשימת קניות משותפת (v3)

רשימת קניות משפחתית שמתעדכנת אצל כולם בזמן אמת. היא מתקינה את עצמה כאפליקציה (PWA), מסדרת את המוצרים לפי מחלקות הסופר ומשתמשת ב-API של איפה זול כדי להראות כמה עולה הסל ואיפה הכי זול. הצד השרתי כתוב ב-Node (`http` + `ws`) עם קובץ JSON אחד, והממשק ב-JavaScript בלי framework.

אפיון מלא וכל מה שהשתנה: [SPEC.md](SPEC.md) (סעיף 8 = v2, סעיף 9 = v3). עיצוב: [design/DESIGN.md](design/DESIGN.md). קטלוג המוצרים: [catalog/README.md](catalog/README.md).

| תיקייה כאן | בשרת |
|---|---|
| `server/` (`server.js`, `package.json`, `package-lock.json`) | `/opt/shopping-server/` |
| `server/data/catalog.json` | `/opt/shopping-server/data/catalog.json` |
| `web/` (`index.html`, `sw.js`, `manifest.webmanifest`, אייקונים, `logo.svg`, `css/`, `js/`) | `/var/www/shopping/` |
| `nginx/shopping-list` | `/etc/nginx/sites-available/` (לא השתנה) |

השרת טוען את המסווג מ-`/var/www/shopping/js/categories.js`, ולכן צריך להעתיק את `web/` לפני ההפעלה מחדש.

## פריסה

**הדרך המומלצת:** `python deploy/build.py` בונה את `dist/shopping-list-v3.zip`. בחבילה יש קוד, קטלוג, `deploy.sh`, `rollback.sh` והוראות ב-`DEPLOY.md`. הסקריפט מריץ ניסיון על עותק של הנתונים, מגבה, מתקין, ומחזיר אוטומטית אם השירות לא עולה.

ידנית:

```bash
# 1. גיבוי של מה שרץ היום (כולל הנתונים)
sudo cp -a /opt/shopping-server /opt/shopping-server.v1-backup
sudo cp -a /var/www/shopping /var/www/shopping.v1-backup

# 2. העתקת הקבצים (מהמחשב עם scp/rsync, ואז:)
sudo cp server/server.js /opt/shopping-server/server.js
sudo mkdir -p /opt/shopping-server/data
sudo cp server/data/catalog.json /opt/shopping-server/data/catalog.json
sudo cp -a web/. /var/www/shopping/

# 3. הרשאות: השרת צריך לכתוב לתיקייה עצמה (בשביל tmp+rename) ולתיקיית uploads/
systemctl show shopping-server -p User          # מי המשתמש של השירות
sudo chown <user> /opt/shopping-server          # רק אם הוא לא root והתיקייה לא שלו

# 4. הפעלה מחדש ובדיקה
sudo systemctl restart shopping-server
sudo journalctl -u shopping-server -n 20        # "listening on :3003 ... v3" + "catalog: N products"
```

התלויות (`qrcode`, `ws`) לא השתנו, ולכן אין צורך ב-`npm install`.

בעלייה הראשונה השרת:
- שומר עותק של `db.json` המקורי בשם `db.json.pre-v2`;
- מוסיף `id` לכל קטגוריה ופריט ו-`key` (מחלקת סופר) לכל קטגוריה שהשם שלה מוכר;
- מנקה הפניות יתומות;
- מעביר תמונות base64 לקבצים ב-`uploads/`.

**סדר הקטגוריות ברשימות הקיימות לא משתנה.** כל משתמש יכול ללחוץ "סדר לפי מחלקות" (עם ביטול).

**גיבוי לילי:** כדאי להוסיף לגיבוי גם את `/opt/shopping-server/uploads/`.

## מחירים (איפה זול)
הפיצ'ר "כמה עולה הסל?" פעיל רק כשהשרת יודע איפה נמצא ה-API של איפה זול. אם איפה זול רץ על אותו שרת (docker compose, פורט 8090):

```bash
echo '{"eifozolUrl": "http://127.0.0.1:8090"}' | sudo tee /opt/shopping-server/config.json
```

אין צורך בהפעלה מחדש: השרת קורא את הקובץ מחדש תוך כמה שניות. כדי לכבות את הפיצ'ר, מוחקים את הקובץ. הפרטים בסעיף 9.8 ב-SPEC.md.

## רענון הקטלוג
על המחשב בבית (ראו `catalog/README.md`), ואז להעתיק רק את `server/data/catalog.json` לשרת. השרת מזהה שהקובץ התחלף ונטען מחדש לבד, בלי הפעלה מחדש.

## חזרה לגרסה הקודמת

```bash
sudo cp /opt/shopping-server.v1-backup/server.js /opt/shopping-server/server.js
sudo cp -a /var/www/shopping.v1-backup/. /var/www/shopping/
sudo systemctl restart shopping-server
```

הגרסה הישנה יודעת לקרוא את `db.json` החדש (היא מתעלמת מהשדות `id`, `key`, `manual`, `doneAt`), ולכן אין צורך לשחזר נתונים. תמונות שהועלו אחרי המעבר לא יוצגו בה.
`db.json.pre-v2` נועד לשחזור חירום בלבד, כי שחזור ממנו מוחק כל שינוי שנעשה אחרי המעבר.

## הרצה מקומית ובדיקות

```bash
cd server && npm install
PORT=3013 WEB_DIR=../web DATA_DIR=/path/to/test-data node server.js
```

`DATA_DIR` צריך להצביע על תיקייה עם עותק של `db.json`, מחוץ לריפו. אל תשימו נתונים אמיתיים בתיקייה הזו.

```bash
BASE=http://localhost:3013 CATALOG_FILE=/path/to/copy-of-catalog.json node tests/api.test.js
node tests/classifier.test.js
node tests/eval-golden.js
node catalog/build-dictionary.js      # אחרי כל שינוי ב-catalog/dictionary/*.json
```

`api.test.js` משנה את קובץ הקטלוג שהוא מקבל, ולכן הוא מסרב לרוץ על `server/data/catalog.json` עצמו. תנו לו עותק.
