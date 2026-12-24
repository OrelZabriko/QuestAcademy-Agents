<div dir="rtl">

# סוכן הנגישות (accessibility)

## תפקיד
בודק שכל מטייל באמת יכול להשתתף בכל מה ששובץ לו: כולם בתוכנית, מדרגות, תזונה, חפיפת שעות, מיטה לכל לילה, וזמני הגעה ויציאה.

## קלט
- `scenario_id`: מזהה התרחיש. ממנו נטענים המטיילים, המגבלות שלהם והתאריכים.
- `plan`: הצעת תוכנית במבנה של `trip_plan`.
- `relaxes` (לא חובה): האילוצים שחלופה מוותרת עליהם. מועבר ל-`tools.everyone_ok` (למשל `everyone_travels`) ול-`tools.candidates`.

## פלט (מובנה, כך שסוכן אחר יכול לצרוך)
אם הכול תקין:

`{ "verdict": "OK", "trace": ["accessibility: ..."] }`

אם יש בעיה:

`{ "verdict": "VETO", "reason": "...", "problems": [{ "problem": "...", "fix": "..." }], "suggestions": [{ "change": "Replace <ID> with <ID> on <date>", "why": "..." }], "trace": ["accessibility: ..."] }`

- `problems`: הבעיה ודרך התיקון, ששתיהן נכתבות בקוד. בחפיפה, במיטות ובזמנים התיקון אומר בדיוק מה לשנות: מי, איזו פעילות, ומה שעת ההתחלה המוקדמת או שעת הסיום המאוחרת.
- `suggestions`: החלפה אחת לכל בעיית מדרגות או תזונה שיש לה החלפה תקינה. במלון השינוי חל על כל השוהים בו (`for <travelers>`), ובפעילות על כל המשתתפים בה באותו יום (`on <date>`).
- בעיה שאין לה החלפה תקינה: התיקון אומר להוציא את המטייל מהפעילות, או לבחור לו מלון אחר.

## איך נבדקת התוכנית
- `tools.everyone_ok`: כל המטיילים בתוכנית (אלא אם החלופה מוותרת על זה).
- `tools.steps_ok`: כל פעילות וכל מלון, רק למטיילים שמשתמשים בהם.
- `tools.diet_ok`: כל ארוחה, רק למטיילים שמשתתפים בה.
- `tools.overlaps`: מטייל בשתי פעילויות באותו זמן.
- `tools.beds_ok`: מיטה אחת בדיוק לכל מטייל בכל לילה, ולא יותר אנשים מהמותר בחדר.
- `tools.timing_ok`: פעילות לפני שהמטייל הגיע, או אחרי שהוא צריך לצאת לשדה או לתחנה.
- כל בעיה, אפילו אחת, היא `VETO`.

## איך נבחרות ההחלפות
1. הקוד מכין לכל בעיית מדרגות או תזונה רשימה של החלפות תקינות: מאותו סוג ובאותו יעד, מתאימה לכל המטיילים שמשתמשים בפריט, פתוחה באותו תאריך, ולא כבר מתוכננת להם באותו יום.
2. אם אין פעילות מאותה קטגוריה, מותרת קטגוריה אחרת. ארוחה מוחלפת רק בארוחה.
3. ה-AI בוחר החלפה אחת לכל בעיה, לפי רצונות המטיילים ואז המחיר, וכותב סיבה קצרה בעברית.
4. אם ה-AI נכשל או בוחר משהו שלא ברשימה, הקוד בוחר את הזולה ביותר ורושם זאת ב-`trace`.

## כלים ונתונים שמותר לו להשתמש בהם
- `tools.everyone_ok`, `tools.steps_ok`, `tools.diet_ok`, `tools.overlaps`, `tools.beds_ok`, `tools.timing_ok`: כל הבדיקות, בקוד בלבד.
- `tools.candidates`: המלונות והפעילויות ביעד, עם שעות הפתיחה בימי הטיול, כדי להכין את רשימות ההחלפה.
- `llm.ask`: קריאה אחת ל-AI, רק כשיש רשימות החלפה, כדי לבחור מתוכן.
- נתונים מחבילת הנתונים בלבד.

## מה אסור לו (גבולות - Guardrails)
- ה-AI לא מחליט: הוא לא משנה את הפסיקה, את הבעיות או את התיקונים. הוא רק בוחר מתוך רשימה שהקוד הכין.
- הקוד מקבל רק מזהה מהרשימה של אותה בעיה. אם בסיבה של ה-AI יש מספר או מזהה אחר, הקוד לא משתמש בה ורושם זאת ב-`trace`.
- לא מוותר על אילוץ אישי של מטייל.
- לא משנה את התוכנית בעצמו. הוא רק מציע, וסוכן המסלול מתקן.
- לא בודק תקציב, חוקי יעד, מסמכים או ימי תחבורה. את אלה בודקים סוכן התקציב וסוכן החוקים.
- מזהה לא קיים לא מפיל אותו: הוא מדלג עליו, כי סוכן החוקים כבר מדווח עליו.
- רשימת ההחלפות בודקת שהמקום פתוח באותו תאריך, אבל לא בשעות שתוכננו. התוכנית המתוקנת חוזרת לסוכן החוקים.

## האם הוא רשאי לפסול (וטו)?
כן, במקרים האלה:
- מטייל חסר בתוכנית.
- מלון או פעילות עם יותר מדרגות ממה שמטייל שמשתמש בהם יכול.
- ארוחה שלא מתאימה לתזונה של מטייל שמשתתף בה.
- מטייל בשתי פעילויות באותו זמן.
- מטייל בלי מיטה, עם שתי מיטות באותו לילה, או חדר עם יותר מדי אנשים.
- פעילות לפני ההגעה או אחרי שצריך לצאת.

הפסילה חוזרת אל סוכן הנסיעות.

## הוראות לסוכן (הפרומפט)
הפרומפט נמצא ב-`yourProjectCode/prompts/accessibility.md`. יחד איתו נשלח ל-AI אובייקט JSON עם רצונות המטיילים, הבעיות ורשימות ההחלפה.

<div dir="ltr">

```text
You are the accessibility agent in a team that plans a group trip.
The code found hotels or activities that some travelers cannot use, because of
steps or diet. For each problem the code already made a list of replacements
that fit all the travelers who use that place.

You get one JSON object with:
- travelers: each traveler's wishes and notes
- problems: each one has a number, the problem, the place to replace, the
  travelers who use it, and the options

Rules:
1. Pick exactly one option for each problem. Use only an "id" from the options
   of that problem.
2. Choose by the travelers' wishes first, then by the price: cheaper is better.
3. Write "why" in short, simple Hebrew: one sentence.
4. In "why", say only which wish or limit of the travelers the new place fits.
   Do not write about prices, do not compare places, do not write numbers, and
   do not name any ID except the old place and the one you picked. Check the spelling.

Return ONLY this JSON, with no other text:
{"picks": [{"number": 1, "id": "<an id from the options>", "why": "<Hebrew sentence>"}]}
```

</div>


## מה למדתי
גם כשה-AI בוחר נכון, ההסבר שלו יכול להיות לא נכון. הקוד יכול לבדוק מזהים ומספרים, אבל לא את המשמעות של משפט. לכן הגבלתי את ה-AI להסביר רק איזה צורך של המטיילים נענה, בלי השוואות ובלי מחירים.

</div>
