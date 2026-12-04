# איפה זול?

אפליקציית אייפון להשוואת מחירים בסופרמרקטים בישראל, על בסיס הקבצים שהרשתות מפרסמות לפי חוק שקיפות המחירים. יש גם גרסת web application (`webapp/`): רשימת קניות משותפת שמשתמשת באותו API.

| מסמך | מה יש בו |
|---|---|
| `docs/plan.html` | התוכנית המלאה |
| `docs/contracts.md` | החוזה המחייב: מבנה הריפו, ה-DB, ה-API וה-iOS |
| `docs/data-notes.md` · `docs/open-questions.md` | ממצאים מהקבצים האמיתיים, ושאלות פתוחות |
| `CLAUDE.md` | הנחיות לסוכן AI |
| `infra/deploy.he.md` | **התקנה על השרת, צעד אחר צעד** |
| `infra/windows/README.he.md` | הסקרייפר במחשב Windows (IP ישראלי) שמעלה קבצים לשרת |
| `ios/README.md` | בניית ה-IPA והתקנה באייפון עם Sideloadly |
| `webapp/README.md` | **גרסת ה-web application:** רשימת קניות משותפת (PWA) עם "כמה עולה הסל?" מעל ה-API |

## איך זה בנוי
```
פורטלי הרשתות ──► scraper (בשרת, או במחשב Windows ──HTTPS──► POST /v1/ingest/files)
                     │
                     ▼
               ארכיון raw (‏/data/raw) ──► Redis ingest:queue ──► parser-worker ──► PostgreSQL
                                                                              (TimescaleDB, PostGIS, pg_trgm)
                                                                                     │
                     אייפון ◄── HTTPS ◄── nginx ◄── api (FastAPI, ‏127.0.0.1:8090) ◄──┘
```

שירותי `docker-compose.yml`:

| שירות | תפקיד |
|---|---|
| `db` | ‏PostgreSQL 16 + TimescaleDB + PostGIS (`timescale/timescaledb-ha:pg16`) |
| `redis` | תור הקבצים לפרסור |
| `migrate` | רץ פעם אחת: `alembic upgrade head`, ואז יוצא |
| `api` | ‏FastAPI על `127.0.0.1:8090` בלבד. nginx מפנה אליו |
| `parser-worker` | קורא קבצים מהתור וטוען אותם ל-DB |
| `scraper` | פרופיל `scraper`: הורדה כל שעה מהשרת, רק לרשתות שהפורטל שלהן עונה מחו"ל |

Docker בונה image אחד (`backend/Dockerfile`, ה-context הוא שורש הריפו). כל ארבעת שירותי הפייתון רצים ממנו.

## הרצה על השרת
המדריך המלא נמצא ב-`infra/deploy.he.md`. בקצרה:
```bash
cp .env.example .env          # ממלאים סודות לפי המדריך (openssl rand -hex 32)
docker compose up -d          # db, redis, migrate, api, parser-worker
curl -fsS http://127.0.0.1:8090/v1/health
```
את הסכמה יוצרת Alembic בשירות `migrate`. **לא** מריצים את `db/schema.sql` ידנית: הוא לעיון בלבד.

## פיתוח מקומי (Windows)
```powershell
# DB מקומי: PostgreSQL 16 + TimescaleDB + PostGIS על פורט 5433
powershell -File infra\windows\local-db.ps1 start      # גם: stop | status | psql | url

# מיגרציות על ה-DB הראשי
cd backend
..\.venv\Scripts\alembic.exe -c alembic.ini upgrade head

# API מקומי
..\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```
ב-URL של ה-DB כותבים `127.0.0.1` ולא `localhost`. במחשב הזה `localhost` נפתר קודם ל-`::1`, וכל חיבור מתעכב בכ-10 שניות.

## בדיקות
בכל הרצה, בדיקות האינטגרציה מוחקות את מסד הבדיקה ויוצרות אותו מחדש. לכן לכל מי שמריץ בדיקות צריך מסד משלו, ושמו מתחיל ב-`eifozol_t_` או מכיל `test`:
```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://eifozol:eifozol-dev@127.0.0.1:5433/eifozol_t_me"
cd backend;  ..\.venv\Scripts\python.exe -m pytest;  ..\.venv\Scripts\ruff.exe check .
cd ..\scraper; ..\.venv\Scripts\python.exe -m pytest;  ..\.venv\Scripts\ruff.exe check .
```
בלי `TEST_DATABASE_URL`, בדיקות האינטגרציה מדולגות.

ב-GitHub Actions:
- `.github/workflows/ci-backend.yml` מריץ ruff ו-pytest על backend ועל scraper מול TimescaleDB אמיתי. אחר כך הוא בונה את ה-image של השרת ובודק אותו: מריץ מיגרציות ובודק ש-`/v1/health` עונה.
- `.github/workflows/ios.yml` בונה IPA לא חתום.

## גיבוי
`infra/backup.sh` מריץ `pg_dump` יומי לקובץ עם תאריך ומוחק גיבויים ישנים. השחזור מתואר ב-`infra/deploy.he.md`.
