<div dir="rtl">

# שלב 1: הסוכן היחיד

## באיזה כלי ומודל בניתם
Python (סקריפט `stage1_single_agent.py` בתיקייה `yourProjectCode`), עם מודל **Gemini 2.5 Flash** דרך `google-genai`.
בחירת ספק ה-AI נעשית בקובץ `.env` (`LLM_PROVIDER` = gemini / claude / openai).

## הפרומפט המלא של הסוכן
הוראות המערכת (system prompt), בדיוק כפי שנשלחו:

<div dir="ltr">

```
You are a travel agent planning a group trip. Read the scenario and the data.
Return ONLY one JSON object that matches the trip_plan schema.
Use only IDs that exist in the data. Respect every traveler's constraints,
entry rules, opening hours, and the group and personal budgets.
If no plan can satisfy everything, return status 'infeasible' with
violated_constraints, 2 alternatives and a question_for_human.
```

</div>


אחרי ההוראות, באותה קריאה אחת, נשלחו: קובץ התרחיש המלא, כל קבצי חבילת הנתונים (`data/*.json`) וסכמת הפלט (`trip_plan.schema.json`).

## על אילו תרחישים הרצתם
"סוף שבוע עמוס" (s2) ו"האותיות הקטנות" (s3).

</div>
