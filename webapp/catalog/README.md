# קטלוג מוצרים מהסופרמרקטים

התיקייה הזאת בונה את `server/data/catalog.json`: רשימה של כל המוצרים שהרשתות הגדולות מוכרות. לכל מוצר נשמרים שם, יצרן, קטגוריה (מחלקה בסופר) ומספר הרשתות שמוכרות אותו.

המקור הוא קובצי המחירים שהרשתות חייבות לפרסם לפי חוק שקיפות המחירים. ההורדה נעשית עם הספרייה [`il-supermarket-scraper`](https://pypi.org/project/il-supermarket-scraper/) (גרסה 1.1.3, מודול `il_supermarket_scarper`). השימוש בה זהה לזה של `eifo-zol`.

הבנייה רצה **על המחשב שלך**, לא על השרת. לשרת מעתיקים רק את הקובץ המוכן.

## השלבים

| שלב | קובץ | מה הוא עושה |
|---|---|---|
| 1 | `scrape.py` | מוריד קובצי PriceFull (קובץ אחד לכל סניף) לתיקייה `catalog/raw/` |
| 2 | `extract.py` | קורא את הקבצים ומאחד מוצרים לפי ברקוד. התוצאה נכתבת ל-`catalog/out/products.jsonl` |
| 3 | `classify-catalog.js` | מסווג כל מוצר עם המסווג של האפליקציה (`web/js/categories.js`) וכותב את `server/data/catalog.json` |

### איך הנתונים מעובדים
- **ברקוד גלובלי** (`ItemType=1`): מוצר עם אותו ברקוד מאוחד בין כל הרשתות.
- **קוד פנימי** (`ItemType=0`, בעיקר ירקות, בשר ומעדנייה במשקל): הקוד תקף רק בתוך הרשת, ולכן הוא לא מאוחד עם רשתות אחרות. המפתח שלו הוא `int:<קוד רשת>:<קוד>`, וב-`catalog.json` אין לו `code`.
- **פופולריות** (`p`): מספר הרשתות שמוכרות את המוצר, מ-1 עד מספר הרשתות שהורדו. הקטלוג ממוין לפיה.
- **שם המוצר**: רמי לוי, קרפור ויוחננוף קוטעים שמות אחרי 20 תווים. השם הנבחר הוא השם המלא שמופיע ברשת אחרת. אם אין כזה, האות הבודדת שנשארה בסוף השם נמחקת.
- **מה מסונן**: שוברים, קופונים, משלוחים, עמלות ותרומות, וגם שורות במחיר 0.05 ₪ ומטה.

## התקנה (פעם אחת)

```powershell
cd <webapp>\catalog
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

אפשר גם להשתמש בסביבה הקיימת של איפה זול (`<eifo-zol>/.venv`), שכבר מותקנת בה הספרייה.

> הפורטלים של הרשתות חוסמים לפעמים כתובות IP מחוץ לישראל. לכן ההורדה צריכה לרוץ מהמחשב בבית.

## רענון ידני

```powershell
cd <webapp>
# 1. בדיקה בלי רשת: אילו רשתות ייכללו ואיפה הקבצים יישמרו
catalog\.venv\Scripts\python catalog\scrape.py --dry-run
# 2. הורדה: 3 סניפים לכל רשת, קבצים מהיום ומאתמול
catalog\.venv\Scripts\python catalog\scrape.py --limit-stores 3
# 3. חילוץ מוצרים
catalog\.venv\Scripts\python catalog\extract.py --in-dir catalog\raw
# 4. בניית המילון, ואחריו סיווג
node catalog\build-dictionary.js
node catalog\classify-catalog.js
```

`extract.py` מדפיס טבלה לפי רשת: כמה קבצים, שורות, ברקודים גלובליים, קודים פנימיים ושורות מסוננות היו, וכמה מוצרים יצאו בסוף. אחר כך מופיעה התפלגות המוצרים לפי מספר הרשתות.

`classify-catalog.js` מדפיס כמה מוצרים נכנסו לכל קטגוריה ואת אחוז המוצרים שנשארו ב"שונות". הוא גם כותב שני דוחות:
- `catalog/out/unclassified.txt`: מוצרים שלא סווגו, הפופולריים ראשונים. זו רשימת העבודה להרחבת `catalog/dictionary/*.json`.
- `catalog/out/classify-report.json`: ספירות לפי קטגוריה והתפלגות רמת הביטחון.

### אפשרויות שימושיות
| פקודה | אפשרות | משמעות |
|---|---|---|
| `scrape.py` | `--chains SHUFERSAL,RAMI_LEVY` | אילו רשתות להוריד. שמות לא מוכרים מודפסים יחד עם הרשימה המלאה |
| `scrape.py` | `--limit-stores 0` | כל הסניפים. זה כבד: מאות קבצים |
| `scrape.py` | `--days-back -1` | בלי סינון לפי תאריך |
| `scrape.py` | `--prune-days 7` | מחיקת הורדות ישנות מ-7 ימים (ברירת המחדל) |
| `extract.py` | `--json-report report.json` | שמירת הדוח לפי רשת כקובץ JSON |
| `classify-catalog.js` | `--min-popularity 2` | רק מוצרים שנמכרים ב-2 רשתות לפחות. כך הקובץ קטן יותר |

`extract.py` קורא רק את קובץ ה-PriceFull החדש ביותר של כל סניף, כך שקבצים ישנים שנשארו ב-`raw/` לא מזיקים. מספיק להוריד כמה סניפים מכל רשת: רוב המוצרים זהים בכל הסניפים.

## העתקה לשרת

הקובץ נכנס לתיקיית `data/` שליד `server.js`, כלומר `/opt/shopping-server/data/catalog.json`, בדיוק כמו המבנה המקומי `server/data/catalog.json`.

```powershell
scp <webapp>\server\data\catalog.json <user>@<server>:/tmp/catalog.json
```
ואז, על השרת:
```bash
sudo mkdir -p /opt/shopping-server/data
sudo mv /tmp/catalog.json /opt/shopping-server/data/catalog.json.new
sudo mv /opt/shopping-server/data/catalog.json.new /opt/shopping-server/data/catalog.json
```
ה-`mv` השני מחליף את הקובץ בפעולה אחת, כך שהשרת אף פעם לא קורא קובץ חצי כתוב.

## רענון אוטומטי (Task Scheduler)

שומרים את הקובץ הבא בשם `<webapp>\catalog\refresh.cmd`. הוא לא נוצר אוטומטית ומותאם למחשב שלך:

```bat
@echo off
cd /d <webapp>
set PY=catalog\.venv\Scripts\python
%PY% catalog\scrape.py --limit-stores 3 || exit /b 1
%PY% catalog\extract.py --in-dir catalog\raw || exit /b 1
node catalog\build-dictionary.js --quiet
node catalog\classify-catalog.js --quiet || exit /b 1
scp -q server\data\catalog.json <user>@<server>:/tmp/catalog.json
```

רישום משימה שרצה כל לילה ב-04:30. הקבצים של רוב הרשתות כבר מתפרסמים עד השעה הזאת.

```powershell
schtasks /Create /TN "ShoppingList\CatalogRefresh" /SC DAILY /ST 04:30 `
  /TR "cmd /c <webapp>\catalog\refresh.cmd > <webapp>\catalog\out\refresh.log 2>&1" `
  /RL LIMITED /F
```

בדיקה והרצה מיידית:
```powershell
schtasks /Query /TN "ShoppingList\CatalogRefresh" /V /FO LIST
schtasks /Run /TN "ShoppingList\CatalogRefresh"
```

ה-`scp` מניח שיש לך כניסה לשרת עם מפתח SSH, בלי סיסמה. את ההחלפה בשרת (שתי פקודות ה-`mv` שלמעלה) מריצים ידנית או עם סקריפט בשרת.

## בדיקות

```powershell
cd <webapp>\catalog
.venv\Scripts\python -m pytest tests -q
```

הקבצים לבדיקה נמצאים ב-`tests/fixtures/` (פחות מ-20KB). אלה קובצי PriceFull אמיתיים מ-29.11.2026, אחד מכל רשת, שקוצצו לכמה שורות. ביניהם קובץ דחוס ב-gzip, קובץ עם BOM וקובץ בלי BOM, וגם קובץ PromoFull שהקוד אמור להתעלם ממנו.

## איך הסיווג משתמש ביצרן ובשם
- **שם היצרן מנוקה** ב-`extract.py`: נמחקים תחיליות כמו `היצרן:` ו-`מיוצר ע"י`, הסיומת המשפטית (בע"מ) וכל מה שאחריה, ח.פ., כתובות (רח', ת.ד, `דרך ... 1`), שנה בסוגריים כמו `(2001` וכל מה שאחרי הפסיק הראשון. ערך שהוא רק ארץ או קוד (`מיוצר בגרמניה`, `קוד יצרן JG`, `שיוך למחסן 17`) הופך ל-`null`. נשמרים עד 40 תווים.
- **השם הנבחר קודם**: `classify-catalog.js` מסווג את השם המלא. רק כשהתוצאה היא "שונות" או ניחוש חלש (ביטחון מתחת ל-0.5) הוא בודק את שאר צורות השם. אם גם הן לא מספיקות, הוא מסווג את השם יחד עם היצרן, ומקבל רק התאמה מדויקת למילון.
- **היצרן כשדה נפרד**: `classify(text, {brand})`. רק סוגים מסוימים של יצרנים מזיזים מוצר: מותגי חיות מחמד, קפואים, חלב (רק `משקה`) ומעדנייה (רק בשר). יצרן של מוצרי שיער הופך `מרכך` למרכך שיער. יצרן תבלינים מעביר ירק יבש באריזה של פחות מ-400 גרם לתבלינים, אלא אם כתוב בשם `טרי`, `קלוף` או `ארוז`. יצרן של גלידות, משקאות או יין (`גלידות`, `פלקו`, `משקאות`, `יקב`, `מבשלת`) קובע את הקטגוריה גם כשהשם עצמו לא נמצא במילון.
- **משקל, נפח וכמות**: שעועית ירוקה, אפונה, ברוקולי וירקות דומים בשקית של 400 גרם ומעלה נחשבים קפואים. פרי שנמכר בליטרים הוא מיץ. סכינים, כוסות וצלחות בחבילה של 10 יחידות ומעלה הם חד-פעמיים.
- **אותיות לועזיות**: `catalog/dictionary/latin.json` מכיל מותגים ומילים באנגלית (Coca-Cola, Nutella, Pampers, milk, bread). מילה בודדת היא באורך 4 אותיות לפחות, ומילים כלליות כמו gold, fresh, zero, mini ו-xl לא נכללות. אימוג'י (🍌, 🥛, 🍞) מסווג רק כשהמילים עצמן לא נמצאו.

## קבצים שנוצרים (לא לערוך ידנית)
- `catalog/raw/`: ההורדות וגם מסד הסטטוס של הספרייה (`raw/status`), שזוכר מה כבר ירד.
- `catalog/out/products.jsonl`: שורה לכל מוצר, עם השדות key, barcode, name, brand, qty, unit, weighted, truncated, chains, popularity, stores ו-names.
- `server/data/catalog.json`: הקובץ בפורמט `{version, builtAt, count, items:[{n, b, c, p, code}]}`. השדה `b` חסר כשהיצרן לא ידוע, והשדה `code` חסר כשלמוצר יש רק קוד פנימי.
