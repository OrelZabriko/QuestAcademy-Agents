# הקוד של צוות הטיולים

## איך מריצים
1. צריך Python 3.10 ומעלה. מהתיקייה הראשית: `pip install -r requirements.txt`
2. נכנסים לתיקיית הקוד: `cd your_solution/yourProjectCode`
3. מעתיקים את `.env.example` לקובץ חדש בשם `.env`, וממלאים בו את המפתחות (ראו בטבלה)
4. מריצים את כל התרחישים: `python main.py s1 s2 s3 s4`, או רק אחד: `python main.py s2`

המפתחות תלויים בספקי ה-AI שבוחרים. צריך למלא רק את המפתחות של הספקים שבהם משתמשים:

| ספק | המפתח ב-`.env` | בשימוש בפרויקט שלי |
|---|---|---|
| Gemini | `GEMINI_API_KEY` | כן, לרוב הסוכנים |
| Claude | `ANTHROPIC_API_KEY` | כן, לסוכן המסלול |
| OpenAI | `OPENAI_API_KEY` | לא, אבל אפשר לבחור בו |

**רוצים ספק אחד לכל הסוכנים?** כותבים את שמו ב-`LLM_PROVIDER`, משאירים את `LLM_PROVIDER_ITINERARY` ואת `LLM_MODEL_ITINERARY` ריקים, וממלאים רק את המפתח שלו. הסבר נוסף נמצא בהמשך, תחת "בחירת מודל".

## פקודות התקנה מלאות לכל מחשב
כולל סביבה נפרדת (`.venv`). מתחילים מהתיקייה הראשית של הפרויקט.

Windows, ב-PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd your_solution\yourProjectCode
copy .env.example .env
```

Windows, ב-CMD:

```bat
python -m venv .venv
.venv\Scripts\activate.bat
pip install -r requirements.txt
cd your_solution\yourProjectCode
copy .env.example .env
```

Mac או Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd your_solution/yourProjectCode
cp .env.example .env
```

אם PowerShell חוסם את `Activate.ps1`, מריצים קודם `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`.

אחר כך ממלאים את המפתחות ב-`.env` ומריצים כמו בשלב 4.

## מה מקבלים
כל ריצה שומרת שני קבצים ב-`your_solution/outputs`: `trip_plan_<id>.json` (התוכנית) ו-`trace_<id>.json` (יומן הריצה).

**שימו לב:** ריצה חדשה קוראת ל-AI, עולה כסף ומחליפה את הקבצים הקיימים של אותו תרחיש.

כדי לבדוק את הקבצים בלי AI ובלי עלות:

```
python ../../instructions_and_data/selfValidationTool/validate.py
```

## הדגמה: איך הצוות מתקן תוכנית שנפסלה
בתוצאות של s1 עד s3 התוכנית אושרה כבר בסבב הראשון, ולכן לא רואים בהן תיקון. לכן הוספתי הדגמה נפרדת: נתתי לצוות תוכנית ל-s2 עם **טעויות שהכנסתי בכוונה**, והסוכנים האמיתיים תיקנו אותה.

| סבב | מה קרה |
|---|---|
| 1 | שלושת הבודקים פסלו: מסעדה סגורה בשבת, חריגה מהתקציב (18,525 ש"ח), מלון עם 24 מדרגות לדנה ומסעדה לא צמחונית לאיתי |
| 2 | סוכן המסלול תיקן את הכול (15,625 ש"ח), ושלושת הבודקים אישרו |

הקבצים נמצאים ב-`veto_demo/`: `bad_plan.json` (התוכנית עם הטעויות), `fixed_plan.json` (אחרי התיקון) ו-`trace.json` (יומן הריצה). זו לא אחת מארבע התוצאות הרשמיות, שנמצאות ב-`outputs`. להרצה חוזרת: `python veto_demo.py` (קורא ל-AI ומחליף את קובצי ההדגמה).

## האם התוצאות יציבות?
הרצתי כל תרחיש לפחות פעמיים. המחיר משתנה מעט, כי ה-AI בוחר בכל פעם שילוב אחר של פעילויות או חדרים. היעד נשאר זהה, והבודק העצמי עבר בכל הריצות.

| תרחיש | עלויות בריצות השונות (ש"ח) | תוצאה |
|---|---|---|
| s1 | 18,950 / 18,045 | אילת, אושר בסבב הראשון |
| s2 | 16,505 / 16,625 / 15,985 | אילת, אושר בסבב הראשון |
| s3 | 18,025 / 19,270 | אילת, אושר בסבב הראשון |
| s4 | לונדון: 21,910 / 23,380<br>אילת: 16,625 / 16,635<br>אתונה: 14,750 / 14,480 | אין תוכנית שעומדת בכל הכללים, כצפוי. אותן 3 חלופות ושאלה לנועה |

בין הריצות תיקנתי ניסוחים קטנים בהוראות ל-AI, ולא את הכללים.

## בחירת מודל
בוחרים ב-`.env` באיזה AI הסוכנים משתמשים. יש שתי רמות:

| הגדרה | על מי היא משפיעה | הערך אצלי |
|---|---|---|
| `LLM_PROVIDER` | ברירת המחדל: כל הסוכנים | `gemini` |
| `LLM_PROVIDER_ITINERARY` | רק סוכן המסלול, במקום ברירת המחדל | `claude` |

כלומר, סוכן המסלול משתמש ב-Claude, וכל שאר הסוכנים ב-Gemini.

### למה שני ספקים?
התכנון הוא המשימה הקשה ביותר, ולכן סוכן המסלול צריך מודל חזק יותר. Claude Sonnet 5.5 חזק יותר מ-Gemini 2.5 Flash, שהוא מודל מהיר וזול. בבדיקות שלי, Gemini Flash חזר על אותו יום וחרג מהתקציב, והתוכנית של Claude עברה את כל הבודקים בניסיון הראשון. לשאר הסוכנים מספיק Gemini Flash, כי הבדיקות והחישובים שלהם נעשים בקוד.

**אפשר לעבוד גם עם ספק אחד.** ההבדל הוא בחוזק של המודל, ולא רק בספק. לכן אפשר לבחור מודל חזק יותר של Gemini (למשל מסדרת Pro), ואז צריך רק `GEMINI_API_KEY`:
- **לכל הסוכנים:** כותבים את שם המודל ב-`GEMINI_MODEL`, ומרוקנים את `LLM_PROVIDER_ITINERARY` ואת `LLM_MODEL_ITINERARY`.
- **רק לסוכן המסלול:** מרוקנים את `LLM_PROVIDER_ITINERARY`, וכותבים את שם המודל ב-`LLM_MODEL_ITINERARY`. זה זול יותר.

את האפשרות הזאת עוד לא בדקתי. התוצאות ב-`outputs` נוצרו עם Claude ו-Gemini Flash.

### איך משנים
- **הספקים האפשריים:** `gemini`, `claude` או `openai`.
- **אם `LLM_PROVIDER_ITINERARY` ריק,** גם סוכן המסלול משתמש בברירת המחדל. במקרה כזה צריך לרוקן או להחליף גם את `LLM_MODEL_ITINERARY`, כי הוא מכיל שם של מודל Claude.
- **לסוכן אחר,** מוסיפים שורה עם השם שלו, למשל `LLM_PROVIDER_BUDGET=claude`.
- **המודל המדויק:** לכל ספק יש שורה משלו (`GEMINI_MODEL`, `CLAUDE_MODEL`, `OPENAI_MODEL`). השורה `LLM_MODEL_ITINERARY` קובעת מודל רק לסוכן המסלול.
- **מפתחות:** צריך מפתח רק לספקים שבוחרים.

## מה יש בתיקייה

| קובץ | תפקיד |
|---|---|
| `main.py` | מריץ תרחישים ושומר את התוצאות |
| `travel_agent.py` | סוכן הנסיעות: גרף LangGraph שמנהל את הצוות |
| `agents/` | סוכני החוקים, המסלול, התקציב והנגישות |
| `prompts/` | ההוראות ל-AI של כל סוכן |
| `tools.py` | החישובים והבדיקות, בלי AI |
| `data_loader.py` | קורא את קובצי הנתונים |
| `llm.py` | החיבור ל-Gemini, Claude ו-OpenAI |
| `run_agent_test.py`, `check_plan.py` | בדיקה של סוכן אחד לבד |
| `veto_demo.py`, `veto_demo/` | הדגמה של פסילה, תיקון ואישור |
| `stage1_single_agent.py`, `stage1_runs/` | הניסוי של שלב 1, עם סוכן יחיד |
