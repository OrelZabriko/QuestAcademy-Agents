<div dir="rtl">

# סוכן הנסיעות (Orchestrator)

## תפקיד
סוכן הנסיעות מנהל את הצוות: הוא מחליט מי עובד ומתי, מעביר את ההודעות בין הסוכנים, סופר את הסבבים, וכשאין תוכנית שעומדת בכל הכללים הוא פונה לנועה עם חלופות. הוא לא מתכנן ולא בודק בעצמו.

## איך הוא בנוי
- **הניהול הוא קוד, לא AI.** סדר העבודה, הסבבים וההחלטות כתובים כגרף של LangGraph בקובץ `yourProjectCode/travel_agent.py`. כך מגבלת הסבבים תמיד נשמרת, ואי אפשר "לדלג" על בדיקה.
- **ה-AI נכנס רק במקום אחד:** ניסוח השאלה לנועה, כשצריך לבחור בין חלופות.
- **הקוד בודק את השאלה של ה-AI:** היא בלי מזהים או מילים באנגלית, יש בה בדיוק סימן שאלה אחד, וכל מספר בה הוא עלות אמיתית של אחת החלופות. אם השאלה לא תקינה, הקוד כותב שאלה בעצמו.

## הוראות (הפרומפט המלא)
הפרומפט נמצא גם בקובץ `yourProjectCode/prompts/travel_agent.md`:

<div dir="ltr">

```text
You are the travel agent. You manage a team that plans a group trip.
No plan keeps all the rules, so the trip organizer must choose between
alternatives. Each alternative gives up one rule.
Write the question that you ask the organizer, in short, simple Hebrew.

You get one JSON object with "alternatives". Each one has:
- city: the destination
- total_cost_ils: the total cost for the group, in shekels
- gives_up: the rule that this alternative gives up
- stays_home: the names of the travelers who do not travel. Empty = everyone travels.

Rules:
1. Use only these facts. Do not add other facts, reasons or advice.
2. Mention every alternative: its city, its cost, what it gives up, and who stays
   home if there is someone.
3. Write only numbers that appear in the facts, as digits, exactly as they are.
   Do not number the alternatives, do not count people, and do not calculate
   differences.
4. Write only in Hebrew letters, without English words or IDs.
5. Do not recommend an alternative. Ask one question: which one to choose.
   It can be two or three short sentences, but write exactly one "?" in the whole
   text, at the end. The other sentences end with a period.

Return ONLY this JSON, with no other text:
{"question": "<the Hebrew question>"}
```

</div>


## סדר עבודה ותלויות

| # | מי | מה קורה | למה בסדר הזה |
|---|---|---|---|
| 1 | סוכן החוקים | בודק אילו יעדים מותרים | אין טעם לתכנן טיול ליעד אסור |
| 2 | סוכן המסלול | בונה תוכנית מלאה, רק ליעדים המותרים | הבודקים צריכים תוכנית כדי לבדוק |
| 3 | סוכן החוקים | בודק את התוכנית: מסמכים, תחבורה ושעות פתיחה | |
| 4 | סוכן התקציב | בודק את תקציב הקבוצה ואת התקציב האישי | |
| 5 | סוכן הנגישות | בודק שכל מטייל יכול להשתתף: מדרגות, אוכל, זמנים ומיטות | |
| 6 | סוכן הנסיעות | מאשר, מחזיר לתיקון או עוצר | הוא מחליט רק אחרי ששמע את כולם |

**התקציב ידוע לפני התכנון:** סוכן המסלול מקבל את תקציב הקבוצה, את התקציבים האישיים ואת המחירים עוד לפני שהוא בוחר טיסות ומלונות. סוכן התקציב מחשב אחר כך את העלות המדויקת, ופוסל אם יש חריגה.

אם סוכן המסלול לא הצליח לבנות תוכנית תקינה, מדלגים על הבודקים ועוברים ישר לשלב 6.

## איך הוא מנהל פסילות
- **פסילה של יעד** (לפני התכנון): היעד יורד מהרשימה, וממשיכים עם היעדים האחרים.
- **פסילה של תוכנית** (אחרי התכנון): שאר הבודקים עדיין בודקים אותה, כדי לאסוף את כל הבעיות בסבב אחד. אחר כך התוכנית חוזרת לסוכן המסלול, יחד עם הסיבות וההצעות לתיקון.
- **עד 3 סבבים.** אם גם בסבב השלישי יש פסילה, סוכן הנסיעות עובר לחפש חלופות.
- **כל חלופה מוותרת על כלל אחד בלבד,** ועוברת את אותם הבודקים, גם היא עד 3 סבבים.

**דוגמה מהריצה של s4:** סוכן התקציב פסל את לונדון 3 פעמים, כי היא עלתה 21,305 ש"ח והתקציב הוא 17,000. סוכן הנסיעות הכין 3 חלופות: לונדון בחריגה מהתקציב, אילת במקום חו"ל, ואתונה בלי יעל. אחר כך הוא שאל את נועה במה לבחור.

## איך הסוכנים מדברים
הסוכנים לא מדברים זה עם זה. סוכן הנסיעות קורא לכל סוכן, מקבל ממנו תשובה ומחליט למי להעביר אותה. כל שלב נרשם ב-`trace` עם מספר השלב, שם הסוכן, הפעולה, סיכום קצר ומספר הסבב.

| פעולה ב-trace | משמעות |
|---|---|
| `propose` | פתיחת משימה או הצעה לטיול |
| `veto` | פסילה של יעד או של תוכנית, עם הסיבה |
| `revise` | החזרה לתיקון, או תוכנית מתוקנת |
| `approve` | אישור |
| `escalate` | פנייה לנועה עם שאלה |

</div>
