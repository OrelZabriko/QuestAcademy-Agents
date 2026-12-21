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
- `suggestions` יכולה להיות ריקה, למשל כשאין אפשרות זולה יותר או כשה-AI לא ענה. הפסילה תקפה גם אז.

## כלים ונתונים שמותר לו להשתמש בהם
- `tools.budget_ok` ו-`tools.plan_cost`: כל חישובי הכסף, בקוד בלבד.
- `tools.candidates`: האפשרויות שקיימות ליעד בתאריכי הטיול.
- `tools.steps_ok` ו-`tools.diet_ok`: כדי לא להציע מקום שמטייל לא יכול להשתמש בו.
- `llm.ask`: קריאה אחת ל-AI, רק כשיש חריגה מתקציב, כדי לבחור מה להציע.
- מחירים מחבילת הנתונים בלבד.

## מה אסור לו (גבולות - Guardrails)
- לא מנחש מספרים: ה-AI לא קובע את הסכום, את הפסילה או את החיסכון. הקוד מחשב מחדש כל חיסכון.
- לא מציע מזהים שלא קיימים: הצעה עם מזהה שלא בתוכנית או לא ברשימת האפשרויות נמחקת, והסיבה נרשמת ב-`trace`.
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
הפרומפט נמצא ב-`yourProjectCode/prompts/budget.md`. יחד איתו נשלח ל-AI אובייקט JSON עם פירוט העלויות, המגבלות, התוכנית והאפשרויות.

```text
You are the budget agent in a team that plans a group trip.
The plan you get costs too much. Suggest how to make it cheaper.

You get one JSON object with:
- problems: which limits are broken
- limits: the group budget and the personal budgets
- cost: the exact cost, already calculated. Do not calculate it again.
- plan: the transport, hotels and activities in the plan now
- candidates: the only options you may use instead

Rules:
1. Use only IDs that appear in "plan" or "candidates". Never invent an ID.
2. Each suggestion is one change, written in exactly one of these two forms:
   - "Replace <ID in the plan> with <cheaper ID from candidates>"
   - "Remove <activity ID in the plan>"
3. Replace only with the same kind: outbound with outbound, return with return,
   hotel with hotel, activity with activity.
4. A change applies to every place in the plan where the ID appears.
5. Start with the changes that save the most. Prefer replacing over removing, but
   an expensive activity with no good replacement can be removed.
6. Respect the travelers: max_steps is the most steps they can climb, and food
   must fit their dietary field.
7. Give 3 to 5 suggestions if you can. Check each kind (outbound, return, hotels,
   activities), and include every kind that can be cheaper.
   If nothing can be cheaper, return an empty list.

Return ONLY this JSON, with no other text:
{"suggestions": [{"change": "Replace <ID> with <ID>", "saves_about": 0}]}

saves_about is your estimate for the whole group, in ILS. The code checks it.
```
