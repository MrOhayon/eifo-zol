# הוראות פריסה — רשימת קניות v3

**מה זה:** עדכון של האתר הקיים `https://shop.example.com` לגרסה v3. הפריסה כבר קיימת: שירות `shopping-server` (Node על 127.0.0.1:3003), קבצי שרת ב-`/opt/shopping-server`, קבצי אתר ב-`/var/www/shopping`, ו-nginx כ-proxy. **מחליפים רק קבצים.** לא מתקינים, לא משנים הגדרות.

## המקור: git
הקוד נפרס מהריפו `MrOhayon/eifo-zol`, מהתיקייה `webapp/` בענף `main`. על השרת יש checkout אחד ב-`/opt/eifo-zol`, ואותו checkout משמש גם את איפה זול עצמו. פורסים רק קומיטים שכבר נמצאים ב-`origin/main`. הקומיט שנפרס נרשם ב-`/opt/shopping-server/.deployed`.

| בריפו | לאן |
|---|---|
| `webapp/server/server.js` | `/opt/shopping-server/server.js` |
| `webapp/server/data/catalog.json` | `/opt/shopping-server/data/catalog.json` |
| `webapp/web/` | `/var/www/shopping/` |
| `webapp/deploy/deploy.sh` | מבצע את העדכון |
| `webapp/deploy/rollback.sh` | מחזיר לגרסה הקודמת |

הדומיין לא נשמר ב-git. `deploy.sh` קורא אותו מקובץ ה-nginx של האתר (זה שמפנה ל-`127.0.0.1:3003`), ואפשר גם לתת אותו ידנית עם `SHOP_DOMAIN=...`.

## אסור
- לגעת ב-`db.json` (נתונים חיים של המשפחה), לפתוח, לערוך או להעתיק אותו החוצה.
- לגעת ב-nginx, ב-systemd unit, בתעודות, ב-`node_modules` או ב-`package.json`. אין צורך ב-`npm install`.
- למחוק גיבויים ב-`/root/attic/`.
- לגעת בשירותים אחרים על השרת.

## צעדים
```bash
[ -d /opt/eifo-zol/.git ] || sudo git clone https://github.com/MrOhayon/eifo-zol.git /opt/eifo-zol
cd /opt/eifo-zol && sudo git fetch origin && sudo git checkout <commit מהמשימה>   # או: git pull --ff-only
sudo bash /opt/eifo-zol/webapp/deploy/deploy.sh 2>&1 | tee /root/shopping-deploy.log
cat /opt/shopping-server/.deployed     # הקומיט שנפרס
```
בסוף צריכה להופיע השורה `RESULT: OK`. חבילת zip (`python webapp/deploy/build.py`) עדיין עובדת באותו אופן, למי שאין לו git על השרת.

## מה הסקריפט עושה
1. **בדיקות:** הרצה כ-root, הפריסה הקיימת במקום, Node 18 ומעלה, ושלמות החבילה, אם הורצה מ-zip.
2. **הרצת ניסיון:** מריץ את השרת החדש על **עותק** של הנתונים בפורט 3093. אם זה נכשל, הסקריפט עוצר **לפני שנגע במשהו**.
3. **גיבוי:** הכול נשמר ל-`/root/attic/shopping-before-v3-<תאריך>`.
4. **התקנה:** מעתיק את הקבצים ושומר על הבעלים וההרשאות הקיימים.
5. **הפעלה מחדש:** אם השירות לא עולה, הסקריפט **מחזיר אוטומטית** את הגרסה הקודמת, כולל הנתונים מהגיבוי.
6. **אימות:** 9 בדיקות (`ok` / `FAIL`), כולל גישה דרך https.

בעלייה הראשונה השרת ממיר את `db.json` לפורמט החדש ושומר את המקור בשם `db.json.pre-v2`. זה צפוי.

## לדווח להבעלים
- את השורה `RESULT:`.
- את 9 שורות הבדיקה (`ok`/`FAIL`).
- את נתיב הגיבוי.
- אם הייתה שגיאה: את 40 השורות האחרונות של `/root/shopping-v3-deploy.log`.

## מחירים מאיפה זול (רק אחרי שאיפה זול מותקן)
הפיצ'ר "כמה עולה הסל?" מוסתר עד שמגדירים את כתובת ה-API של איפה זול. **לא לעשות את זה לפני שאיפה זול רץ ו-`curl -s http://127.0.0.1:8090/v1/health` מחזיר `"status":"ok"`.** אז:
```bash
echo '{"eifozolUrl": "http://127.0.0.1:8090"}' | sudo tee /opt/shopping-server/config.json
```
אין צורך בהפעלה מחדש.

## אם משהו לא בסדר אחרי הפריסה
- האתר לא עובד או מציג שגיאה, אבל הנתונים תקינים: להריץ `sudo bash /root/shopping-list-v3/rollback.sh`. הפקודה מחזירה רק את הקוד, וכל מה שהמשתמשים הוסיפו נשמר.
- **רק אם הנתונים עצמם נהרסו**, ורק אחרי אישור של הבעלים: `sudo bash /root/shopping-list-v3/rollback.sh "$(cat /root/attic/shopping-last-backup)" --with-data`. הפקודה מחזירה גם את `db.json` מהגיבוי, ושינויים שנעשו אחרי הפריסה יאבדו.
- אחרי חזרה לגרסה הקודמת, תמונות שהועברו לקבצים לא יוצגו בגרסה הישנה. הן לא נמחקות, והן יחזרו אם יעלו שוב את v3.
