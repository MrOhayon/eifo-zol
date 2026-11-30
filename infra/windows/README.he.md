# איפה זול? — הסקרייפר על המחשב בבית (Windows)

השרת יושב מחוץ לישראל, ואתרי המחירים של הרשתות חוסמים לפעמים כתובות IP מחו״ל. לכן ההורדה רצה על המחשב שלך (IP ישראלי) והקבצים נשלחים לשרת.

כל שעה, Task Scheduler מריץ את הסקרייפר פעם אחת. בכל ריצה הוא:

1. מוריד מכל רשת רק קבצים חדשים או כאלה שהתוכן שלהם השתנה: Stores, PriceFull, PromoFull.
2. שומר כל קובץ כ־gzip בארכיון המקומי: `RAW_ARCHIVE_DIR\<רשת>\<תאריך>\<שם הקובץ>.xml.gz`.
3. מעלה כל קובץ לשרת (`POST /v1/ingest/files`, עם `INGEST_TOKEN`). אם העלאה נכשלה, היא תנוסה שוב בריצה הבאה, מהארכיון. קובץ שכבר עלה לא נשלח שוב.

כל הפקודות כאן רצות מתיקיית הריפו (`E:\GIT\eifo-zol`) ב־PowerShell.

## 1. פעם אחת: קובץ `.env`

אם עדיין אין קובץ `.env` בשורש הריפו, צור אותו מ־`.env.example`. הקובץ לא נכנס ל־git.

```powershell
Copy-Item .env.example .env
notepad .env
```

אלה השורות שהסקרייפר על המחשב צריך:

```ini
SCRAPER_SINK=upload
UPLOAD_URL=https://api.example.com/v1/ingest/files
INGEST_TOKEN=<הערך מהשרת, ראה למטה>
RAW_ARCHIVE_DIR=data\raw
ENABLED_SCRAPERS=<הרשתות שלא ענו מהשרת בשלב 9 של infra/deploy.he.md>
```

- `RAW_ARCHIVE_DIR` חייב להיות נתיב של Windows. אפשר נתיב יחסי לריפו (`data\raw`) או מלא (`D:\eifozol\raw`). הערך `/data/raw` שב־`.env.example` מיועד ל־Docker; הסקריפט יעצור ויתריע אם השארת אותו.
- את `INGEST_TOKEN` לא יוצרים כאן. הוא נוצר בשרת בשלב 2 של `infra/deploy.he.md`, ומעתיקים אותו משם. בשרת:
  `grep ^INGEST_TOKEN= /opt/eifo-zol/.env`
  טוקן שונה מזה שבשרת גורם לכל העלאה להחזיר `401` (ראה סעיף 6).
- `ENABLED_SCRAPERS` במחשב כולל רק את הרשתות שהשרת לא מצליח להוריד בעצמו: אלה שלא ענו בבדיקה של שלב 9 ב-`infra/deploy.he.md`, למשל `RAMI_LEVY,YOHANANOF`. רשת שגם השרת מוריד (`SERVER_SCRAPERS`) תרד פעמיים ותעלה פעמיים. רק אם הפרופיל `scraper` לא מופעל בשרת בכלל, המחשב מוריד את כל שש הרשתות:
  `ENABLED_SCRAPERS=SHUFERSAL,RAMI_LEVY,YOHANANOF,VICTORY_NEW_SOURCE,YAYNO_BITAN_AND_CARREFOUR,MAHSANI_ASHUK_NEW_SOURCE`

הגדרות רשות. אם לא כתבת אותן, נלקחת ברירת המחדל:

| משתנה | ברירת מחדל | מה זה |
|---|---|---|
| `SCRAPER_FILE_TYPES` | `STORE_FILE,PRICE_FULL_FILE,PROMO_FULL_FILE` | סוגי קבצים להורדה. אפשר להוסיף `PRICE_FILE,PROMO_FILE` (עדכונים שעתיים), אבל רק אחרי שמוודאים שהפרסר בשרת מטפל בהם |
| `SCRAPER_DAYS_BACK` | `1` | קבצי מחיר ומבצע מהיום ומאתמול בלבד, לפי התאריך שבשם הקובץ. קבצי Stores תמיד יורדים. `all` מבטל את הסינון |
| `SCRAPER_ARCHIVE_KEEP_DAYS` | `0` (שומר הכול) | מוחק מהארכיון המקומי קבצים שכבר עלו לשרת והם ישנים מ־N ימים. מומלץ `14`: הארכיון המלא נשמר גם בשרת |
| `SCRAPER_UPLOAD_CONCURRENCY` | `4` | כמה העלאות רצות במקביל. nginx בשרת מקבל עד 8 העלאות במקביל מאותו IP |
| `SCRAPER_UPLOAD_ATTEMPTS` | `5` | כמה ניסיונות לכל קובץ בתוך ריצה אחת, עם המתנה שגדלה בין ניסיון לניסיון |
| `SCRAPER_MAX_DELIVERY_ATTEMPTS` | `48` | אחרי כמה ריצות שנכשלו מפסיקים לנסות קובץ |
| `SCRAPER_PROCESSES` | מספר הרשתות (עד 6) | כמה רשתות יורדות במקביל |
| `SCRAPER_STATE_DIR` | `RAW_ARCHIVE_DIR\_state` | תיקיית המצב: מה כבר ירד, מה כבר עלה, לוגים |
| `SCRAPER_LOG_LEVEL` | `INFO` | `DEBUG` לבדיקות |

## 2. בדיקה ידנית לפני שמתזמנים

ריצה קטנה, שלושה קבצים משופרסל, עם הפלט על המסך:

```powershell
powershell -ExecutionPolicy Bypass -File infra\windows\scraper-task.ps1 once -Chain SHUFERSAL -Limit 3
```

בסוף מופיעה שורת `pass finished`. אם הכול עבד, תראה בה `deliver: ok=3 failed=0` ו־`runner exit code: 0`.

## 3. רישום המשימה המתוזמנת

```powershell
powershell -ExecutionPolicy Bypass -File infra\windows\scraper-task.ps1 register
```

- המשימה נקראת `EifoZol Scraper`. הריצה הראשונה מתחילה שתי דקות אחרי הרישום, ומשם כל 60 דקות. אפשר לשנות עם `-IntervalMinutes 30`.
- היא רצה עם `pythonw.exe`, כך שלא קופץ חלון.
- היא רצה רק כשאתה מחובר למחשב, ולא שומרת סיסמה. אם המחשב היה כבוי או במצב שינה, הריצה שהוחמצה תתבצע ברגע שהוא חוזר.
- אם ריצה עדיין רצה כשמגיע הזמן לריצה הבאה, הריצה החדשה מדולגת. אחרי 3 שעות הריצה נעצרת.

פקודות נוספות:

```powershell
# מצב המשימה, תוצאת הריצה האחרונה, הריצה הבאה, וסוף הלוג
powershell -ExecutionPolicy Bypass -File infra\windows\scraper-task.ps1 status

# להריץ את המשימה עכשיו, ברקע
powershell -ExecutionPolicy Bypass -File infra\windows\scraper-task.ps1 start

# לנסות שוב רק את ההעלאות שנכשלו, בלי להוריד
powershell -ExecutionPolicy Bypass -File infra\windows\scraper-task.ps1 deliver

# למחוק את המשימה (הארכיון לא נמחק)
powershell -ExecutionPolicy Bypass -File infra\windows\scraper-task.ps1 unregister
```

אם הקובץ `.env` נמצא במקום אחר: `-EnvFile D:\path\to\.env`. ב־`register` צריך להוסיף את זה אחרי כל שינוי של מיקום הקובץ.

## 4. איפה הכול נמצא

| מה | איפה |
|---|---|
| ארכיון הקבצים | `RAW_ARCHIVE_DIR\<SLUG>\<YYYY-MM-DD>\*.xml.gz`, למשל `data\raw\SHUFERSAL\2026-11-29\PriceFull7290027600007-001-036-20261129-030000.xml.gz` |
| לוג | `RAW_ARCHIVE_DIR\_state\logs\runner.log` (מתחלף כל 5MB, נשמרים 5 קבצים) |
| שגיאות הגדרה (כש־`.env` שבור) | `scraper-runner-error.log` בשורש הריפו |
| מה כבר ירד מכל רשת | `RAW_ARCHIVE_DIR\_state\status\<SLUG>.sqlite3` |
| מה כבר עלה לשרת | `RAW_ARCHIVE_DIR\_state\deliveries.sqlite3` |
| קבצים פגומים שלא נכנסו לארכיון | `RAW_ARCHIVE_DIR\_state\quarantine\` |

אסור למחוק את `_state`. בלעדיו הסקרייפר לא יודע מה כבר ירד, וימשוך שוב את כל קבצי היום והאתמול מכל הרשתות. ההעלאה לשרת עצמה לא תוכפל, כי השרת מזהה קובץ שכבר קיבל לפי השם וה־sha256 ועונה `skipped`.

## 5. קודי יציאה (`Last result` ב־status)

| קוד | פירוש |
|---|---|
| `0` | הכול עבר |
| `1` | חלק מהקבצים לא ירדו או לא עלו, או שרשת לא החזירה אף קובץ. מה שלא עבר ינוסה שוב בריצה הבאה. הפרטים בלוג |
| `2` | שגיאת הגדרה ב־`.env`. ראה `scraper-runner-error.log` |
| `3` | ריצה אחרת עדיין רצה, ולכן הריצה הזו דולגה |
| `267009` | המשימה רצה עכשיו |

## 6. תקלות מוכרות

- **מחסני השוק (`MAHSANI_ASHUK_NEW_SOURCE`) לא מוריד כלום.** בלוג תופיע השורה `the portal listed no files`. הסיבה היא באג בספריית `il-supermarket-scraper` 1.1.3: הספרייה מדלגת על הרשת כש־`getbranches` מחזיר רשימה ריקה. התיקון צריך להיכנס ל־fork של הספרייה. עד אז הרשת הזו מחזירה את קוד היציאה `1` בכל ריצה. אפשר להוציא אותה זמנית מ־`ENABLED_SCRAPERS`.
- **`HTTP 401` בלוג.** הטוקן ב־`.env` לא זהה לזה שבשרת. ההעלאות נעצרות, והקבצים מחכים בארכיון עד שהטוקן יתוקן. אחרי התיקון מריצים `deliver`.
- **הריצה הראשונה ארוכה.** היא מורידה את כל קבצי ה־Full של היום ושל אתמול, מכל הסניפים של כל הרשתות: אלפי קבצים, בערך GB אחד בדחיסה. הריצות שאחריה מורידות רק קבצים חדשים.
- **מקום בדיסק.** שופרסל לבדה מפרסמת כ־290KB דחוס לכל סניף ביום. הגדר `SCRAPER_ARCHIVE_KEEP_DAYS=14` כדי שהארכיון המקומי לא יגדל בלי סוף.

## 7. מסד נתונים מקומי לפיתוח (לא חלק מהסקרייפר)

הסקריפט `infra\windows\local-db.ps1` מפעיל PostgreSQL 16 נייד, עם TimescaleDB, PostGIS ו־pg_trgm, בלי התקנה ובלי הרשאות מנהל. הוא מאזין בפורט 5433, הקבצים שלו ב־`E:\GIT\.tools\pg-eifo` והנתונים ב־`E:\GIT\.tools\pgdata-eifo`.

```powershell
powershell -File infra\windows\local-db.ps1 start    # מפעיל (ויוצר בפעם הראשונה)
powershell -File infra\windows\local-db.ps1 status
powershell -File infra\windows\local-db.ps1 psql     # psql למסד eifozol
powershell -File infra\windows\local-db.ps1 url      # מדפיס את DATABASE_URL
powershell -File infra\windows\local-db.ps1 stop
```

השרת המקומי לא רץ כשירות, ולכן אחרי הפעלה מחדש של המחשב צריך להריץ `start` שוב.
