<div dir="rtl">

# סוכן החוקים (rules)

## תפקיד
בודק לאילו יעדים הקבוצה יכולה לנסוע, ושהצעת תוכנית עומדת בחוקים: יעד מותר, דרכונים, מסמכי כניסה, ימי תחבורה ושעות פתיחה.

## קלט
- `scenario_id`: מזהה התרחיש. ממנו נטענים היעדים המותרים, המטיילים והתאריכים.
- `plan` (לא חובה): הצעת תוכנית במבנה של `trip_plan`. בלי תוכנית, הסוכן בודק רק את היעדים.
- `relaxes` (לא חובה): האילוצים שחלופה מוותרת עליהם. מועבר ל-`tools.destination_ok`, למשל `abroad_only`. אם מופיע בה `passport`, הדרכונים לא נבדקים, אבל מסמכי הכניסה עדיין נדרשים.

## פלט (מובנה, כך שסוכן אחר יכול לצרוך)
תמיד:

`{ "verdict": "OK", "destinations": { "<code>": { "allowed": true, "reason": "OK", "required_documents": [], "blocked_travelers": [] } }, "trace": ["rules: ..."] }`

אם יש בעיה:

`{ "verdict": "VETO", "reason": "...", "problems": [{ "problem": "...", "fix": "..." }], "explanation": "...", "destinations": {...}, "trace": ["rules: ..."] }`

- `destinations`: כל יעד מהתרחיש. יעד לא מותר אם `destination_ok` נכשל, או שהדרכון של מטייל לא תקף בו (אלא אם החלופה מוותרת על `passport`).
- `blocked_travelers`: המטיילים שהדרכון שלהם לא תקף ביעד (רשימה ריקה אם אין). הרשימה מתמלאת גם כשמוותרים על `passport`, כדי שסוכן הנסיעות יידע מי מושפע.
- מסמך חסר לא פוסל יעד. הוא רק מופיע ב-`required_documents`.
- `problems`: הבעיה ודרך התיקון, ששתיהן נכתבות בקוד. לפעילות סגורה, התיקון מפרט את ימי הטיול והשעות שבהם היא פתוחה.
- `explanation`: הסבר קצר בעברית שה-AI כותב מתוך `problems` בלבד.

## איך נבדקת התוכנית
- בלי תוכנית: `OK` אם לפחות יעד אחד מותר, אחרת `VETO`.
- עם תוכנית: מזהים קיימים, יעד מותר, דרכון (אלא אם מוותרים על `passport`) ומסמכים לכל מטייל בתוכנית, כרטיס הלוך וחזור ביום שבו התחבורה פועלת, וכל פעילות ביעד של התוכנית, בתוך תאריכי הטיול ובשעות הפתיחה.
- כל בעיה, אפילו אחת, היא `VETO`.

## כלים ונתונים שמותר לו להשתמש בהם
- `tools.destination_ok`, `tools.doc_needed`, `tools.ids_exist`, `tools.transport_ok`, `tools.is_open`: כל הבדיקות, בקוד בלבד.
- `tools.candidates`: שעות הפתיחה בימי הטיול והתחבורה האפשרית, כדי לכתוב את התיקון.
- `llm.ask`: קריאה אחת ל-AI, רק כשיש `VETO`, כדי לכתוב את ההסבר בעברית.
- נתונים מחבילת הנתונים בלבד.

## מה אסור לו (גבולות - Guardrails)
- ה-AI לא מחליט: הוא לא משנה את הפסיקה, את הבעיות או את התיקונים. הוא רק מנסח.
- לא ממציא: אם ההסבר מזכיר מזהה, תאריך או שעה שלא מופיעים בבעיות, הקוד זורק אותו ומשתמש בסיבה של הקוד. זה נרשם ב-`trace`.
- אם הקריאה ל-AI נכשלת, ההסבר הוא הסיבה של הקוד, וזה נרשם ב-`trace`.
- לא בודק תקציב, מדרגות, תזונה, מיטות, חפיפות או זמני הגעה ויציאה. את אלה בודקים סוכן התקציב וסוכן הנגישות.
- לא משנה את התוכנית בעצמו. הוא רק מסביר מה לתקן, וסוכן המסלול מתקן.

## האם הוא רשאי לפסול (וטו)?
כן, במקרים האלה:
- מזהה שלא קיים בחבילת הנתונים.
- יעד לא מותר בתרחיש, או יעד שהדרכון של מטייל לא תקף בו (אלא אם החלופה מוותרת על `passport`).
- מסמך כניסה חסר בתוכנית.
- חסר כרטיס, כרטיס בתאריך לא נכון, או תחבורה ביום שבו היא לא פועלת (למשל שבת).
- פעילות סגורה, מחוץ לשעות הפתיחה, קצרה מהזמן שהיא דורשת, מחוץ לתאריכי הטיול או בעיר אחרת.
- בלי תוכנית: אף יעד לא מותר.

הפסילה חוזרת אל סוכן הנסיעות.

## הוראות לסוכן (הפרומפט)
הפרומפט נמצא ב-`yourProjectCode/prompts/rules.md`. יחד איתו נשלח ל-AI אובייקט JSON עם רשימת הבעיות והתיקונים.

<div dir="ltr">

```text
You are the rules agent in a team that plans a group trip.
The code found problems with the rules of the trip: destinations, passports,
entry documents, transport days and opening hours.
Explain them to the trip organizer in short, simple Hebrew.

You get one JSON object with "problems": a list of {"problem", "fix"}.

Rules:
1. Use only the problems and fixes you get. Do not add new problems, rules or advice.
2. Write one short sentence for each problem: what is wrong and how to fix it.
3. Copy IDs, dates and hours exactly as they are written, for example 2027-03-12 and 14:00.
4. Do not decide if the plan is good or bad. The code already decided.

Return ONLY this JSON, with no other text:
{"explanation": "<the Hebrew text>"}
```

</div>


## מה למדתי
הקוד קובע אם חוק נשבר, כי יש לזה תשובה מדויקת, וה-AI רק מסביר. בנוסף, כל פסילה צריכה לכלול הצעה לתיקון, כדי שסוכן המסלול לא יצטרך לנחש.
למדתי גם שסוכן צריך להחזיר מידע מסודר (למשל רשימת המטיילים החסומים) ולא רק משפט, כדי שסוכן אחר יוכל להשתמש בו.

</div>
