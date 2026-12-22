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
