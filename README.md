<div dir="rtl">

# The Trip Quest

**מה בניתי:** צוות של 5 סוכנים שמתכנן טיול קבוצתי ל-5 אנשים: סוכן נסיעות שמנהל, וסוכני חוקים, מסלול, תקציב ונגישות. אם אין תוכנית שעומדת בכל הכללים, הצוות מכין לפחות 2 חלופות ושואל את נועה במה לבחור.

**באיזה כלי ומודל:** Python עם LangGraph. סוכן המסלול משתמש ב-Claude Sonnet 5.5, ושאר הסוכנים ב-Gemini 2.5 Flash. הקוד, ולא ה-AI, מחשב עלויות ובודק את הכללים.

**איך מריצים:** מתקינים עם `pip install -r requirements.txt` (הגרסאות בקובץ קבועות, כדי שיותקנו אותן ספריות שאיתן בדקתי את הפרויקט), מעתיקים את `.env.example` ל-`.env` וממלאים מפתחות, ומריצים `python main.py s1 s2 s3 s4` מתוך `your_solution/yourProjectCode` (אפשר גם תרחיש אחד). ההוראות המלאות ל-Windows, Mac ו-Linux נמצאות [ב-README של הקוד](your_solution/yourProjectCode/README.md).

**איפה התוצאות:** התוכניות ויומני הריצה של 4 התרחישים נמצאים ב-[`your_solution/outputs`](your_solution/outputs).

**לפתוח את דפי הטיול בלחיצה, בלי להתקין כלום:** [תרחיש 1](https://orelzabriko.github.io/QuestAcademy-Agents/your_solution/yourProjectCode/pages/trip_s1.html) | [תרחיש 2](https://orelzabriko.github.io/QuestAcademy-Agents/your_solution/yourProjectCode/pages/trip_s2.html) | [תרחיש 3](https://orelzabriko.github.io/QuestAcademy-Agents/your_solution/yourProjectCode/pages/trip_s3.html) | [תרחיש 4, השאלה לנועה](https://orelzabriko.github.io/QuestAcademy-Agents/your_solution/yourProjectCode/pages/trip_s4.html) | [הבחירה של נועה](https://orelzabriko.github.io/QuestAcademy-Agents/your_solution/yourProjectCode/pages/final_trip_s4.html)

**ליצור את הדפים בעצמכם:** מתוך `your_solution/yourProjectCode` מריצים `python report.py s1 s2 s3 s4`, ופותחים את `pages/trip_s2.html` בלחיצה כפולה. זה בלי AI ובלי מפתחות.

**נועה מחליטה:** בתרחיש 4 אין תוכנית שעומדת בכל הכללים, ולכן הצוות מציע 3 חלופות ושואל את נועה. `python choose.py s4` מציג את השאלה, ו-`python choose.py s4 ETH` שומר את הבחירה באילת כטיול הסופי.

![דף הטיול של תרחיש 2](your_solution/yourProjectCode/pages/page_s2.png)

</div>
