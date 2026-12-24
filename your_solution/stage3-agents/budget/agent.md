<div dir="rtl">

# סוכן התקציב (budget)

## תפקיד
מחשב את העלות המדויקת של הצעת תוכנית, בודק אותה מול תקציב הקבוצה והתקציבים האישיים, ומציע מה לקצץ אם יש חריגה.

## קלט
- `scenario_id`: מזהה התרחיש. ממנו נטענים התקציבים, המטיילים והתאריכים.
- `plan`: הצעת תוכנית במבנה של `trip_plan`, עם מזהים מחבילת הנתונים.
- `relaxes` (לא חובה): האילוצים שחלופה מוותרת עליהם. אם מופיע בה `budget`, מגבלות התקציב לא נבדקות.

## פלט (מובנה, כך שסוכן אחר יכול לצרוך)
אם התוכנית בתקציב:

`{ "verdict": "OK", "total": 0, "by_category": {...}, "per_traveler": {...}, "trace": ["..."] }`

אם יש חריגה:

`{ "verdict": "VETO", "reason": "...", "total": 0, "by_category": {...}, "per_traveler": {...}, "suggestions": [{ "change": "Replace <ID> with <ID>", "saves_about": 0 }], "trace": ["..."] }`

- `saves_about` הוא החיסכון של אותו שינוי לבדו, לכל הקבוצה. לא מחברים כמה הצעות יחד.
- `suggestions` כוללת לפחות הצעה אחת מכל סוג שאפשר להוזיל: טיסת הלוך, טיסת חזור, מלון, פעילויות.
- `suggestions` יכולה להיות ריקה, למשל כשאין אפשרות זולה יותר. הפסילה תקפה גם אז.

## איך נבחרות ההצעות
1. הקוד מוצא את כל השינויים האפשריים שחוסכים כסף, ומחשב כמה כל אחד חוסך.
2. ה-AI בוחר מהרשימה 3 עד 5 שינויים, לפי החיסכון ורצונות המטיילים.
3. אם ה-AI דילג על סוג שאפשר להוזיל, או שהקריאה אליו נכשלה, הקוד מוסיף את השינוי שחוסך הכי הרבה מאותו סוג ורושם זאת ב-`trace`. הבחירה הזאת היא לפי כסף בלבד, בלי להתחשב ברצונות.

## כלים ונתונים שמותר לו להשתמש בהם
- `tools.budget_ok` ו-`tools.plan_cost`: כל חישובי הכסף, בקוד בלבד.
- `tools.candidates`: האפשרויות שקיימות ליעד בתאריכי הטיול.
- `tools.steps_ok` ו-`tools.diet_ok`: כדי לא להציע מקום שמטייל לא יכול להשתמש בו.
- `llm.ask`: קריאה אחת ל-AI, רק כשיש חריגה מתקציב, כדי לבחור מתוך רשימת השינויים שהקוד מצא.
- מחירים מחבילת הנתונים בלבד.

## מה אסור לו (גבולות - Guardrails)
- לא מנחש מספרים: ה-AI לא קובע את הסכום, את הפסילה או את החיסכון. כל חיסכון מחושב בקוד.
- לא מציע מזהים שלא קיימים: הצעה של ה-AI שלא מופיעה ברשימת השינויים שהקוד מצא נמחקת, וזה נרשם ב-`trace`.
- לא מציע שני שינויים לאותו מזהה בתוכנית.
- לא מציע שינוי שלא חוסך כסף, או החלפה בין סוגים שונים (למשל מלון בפעילות).
- לא משנה את התוכנית בעצמו. הוא רק מציע, וסוכן המסלול מתקן.
- לא בודק שעות וזמנים של ההצעות. התוכנית המתוקנת חוזרת לבדיקה אצל שאר הסוכנים.

## האם הוא רשאי לפסול (וטו)?
כן, במקרים האלה:
- העלות הכוללת גבוהה מתקציב הקבוצה.
- החלק של מטייל גבוה מהתקציב האישי שלו.
- אי אפשר לתמחר את כל התוכנית (למשל מזהה לא קיים), או שהסכום שכתוב ב-`budget.total` לא נכון. במקרים האלה אין הצעות קיצוץ.

הפסילה חוזרת אל סוכן הנסיעות.

## הוראות לסוכן (הפרומפט)
הפרומפט נמצא ב-`yourProjectCode/prompts/budget.md`. יחד איתו נשלח ל-AI אובייקט JSON עם פירוט העלויות, המגבלות, התוכנית, האפשרויות ורשימת השינויים שמותר לבחור מהם.

<div dir="ltr">

```text
You are the budget agent in a team that plans a group trip.
The plan you get costs too much. Choose the best ways to make it cheaper.

You get one JSON object with:
- problems: which limits are broken
- limits: the group budget, and each traveler's personal budget and wishes
- cost: the exact cost, already calculated. Do not calculate it again.
- plan: the transport, hotels and activities in the plan now
- candidates: details about the transport, hotels and activities
- changes: every change you may suggest, with its kind and what it saves

The code already checked the changes: the IDs are real, the savings are exact,
and the travelers can use the new place. Your job is only to choose.

Rules:
1. Choose only from "changes". Copy the text of "change" exactly as it is.
2. Choose 3 to 5 changes, or fewer if the list is shorter.
3. Include at least one change of every kind that appears in "changes".
4. Choose at most one change for each ID that is in the plan now.
5. Prefer changes that save a lot and hurt the travelers' wishes the least.
6. A change applies to every place in the plan where the ID appears.
7. Do not replace an activity with one that is already in the plan, and try not
   to remove the only meal. Prefer to replace food with other food.

Return ONLY this JSON, with no other text:
{"suggestions": [{"change": "<copied from changes>", "saves_about": 0}]}

Copy saves_about from the same change.
```

</div>


## מה למדתי
כשה-AI חיפש לבד מה לקצץ, התוצאות לא היו עקביות: לפעמים הוא דילג על סוג שלם של הוצאות, ולפעמים הציע שינוי שמפר אילוץ של מטייל. כשהקוד מכין רשימה של שינויים תקינים וה-AI רק בוחר מתוכה, ההצעות אמינות.

</div>