"""The rules agent: checks where the group may go, and that a plan keeps the rules.

Rules here means: allowed destinations, passports, entry documents, transport
days and opening hours. Every check is done in code with tools.py.
The AI is called only on a VETO, to explain the problems in Hebrew. It never
changes the verdict, and the code checks that it did not invent IDs, dates or hours.

Run its test: python run_agent_test.py rules
"""

import json
import re
from pathlib import Path

import llm
import tools
from data_loader import load_all

PROMPT_FILE = Path(__file__).resolve().parents[1] / "prompts" / "rules.md"

# Dates and hours in a text, like 2027-03-12 and 14:00. (?<!\d) and (?!\d) are
# used and not \b, because \b does not work next to Hebrew letters.
DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
TIME = re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)")

NO_DESTINATION = (
    "No destination is allowed for the whole group. Ask the human which rule can be relaxed."
)


def rules(state: dict) -> dict:
    """Check the destinations, and the plan if there is one.

    Input: state with "scenario_id", and optional "plan" (a trip_plan dict) and
        "relaxes" (alternative["relaxes"], passed to tools.destination_ok).
        If relaxes has "passport", passports are not checked. Entry documents
        are still required.
    Output: verdict ("OK" or "VETO"), destinations, trace.
        destinations = {code: {"allowed", "reason", "required_documents",
        "blocked_travelers"}} for every destination in the scenario.
        A missing document does not ban a destination, it is only listed in
        required_documents. blocked_travelers = the travelers whose passport is
        not valid there. It is filled also when "passport" is relaxed, so the
        travel agent knows who is affected.
        A VETO also has reason, problems [{"problem", "fix"}] and explanation.

    Without a plan: OK if at least one destination is allowed.
    With a plan: OK only if the plan has no problem at all.

    Example: rules({"scenario_id": "<id>", "plan": plan})
        -> {"verdict": "VETO", "reason": "<activity_id> is closed on sat (...)",
            "problems": [{"problem": "...", "fix": "..."}], ...}
    """
    data = load_all(state["scenario_id"])
    plan, relaxes = state.get("plan"), state.get("relaxes")

    destinations = _check_destinations(data, relaxes)
    trace = []
    for code, info in destinations.items():
        if info["allowed"]:
            line = f"rules: {code} allowed"
        else:
            line = f"rules: {code} not allowed: {info['reason']}"
        if info["required_documents"]:
            line += f" (needs {', '.join(info['required_documents'])})"
        trace.append(line)
    allowed = [code for code, info in destinations.items() if info["allowed"]]

    if not plan:
        if allowed:
            trace.append(f"rules: OK, no plan to check, allowed: {', '.join(allowed)}")
            return {"verdict": "OK", "destinations": destinations, "trace": trace}
        problems = [
            {
                "problem": f"{code} is not allowed: {info['reason']}",
                "fix": NO_DESTINATION,
            }
            for code, info in destinations.items()
        ]
    else:
        problems = _check_plan(plan, data, relaxes, allowed)
        if not problems:
            trace.append(f"rules: OK, the plan to {plan.get('destination')} keeps all the rules")
            return {"verdict": "OK", "destinations": destinations, "trace": trace}

    # dict.fromkeys removes duplicates and keeps the order
    reason = "; ".join(dict.fromkeys(p["problem"] for p in problems))
    trace += [f"rules: VETO {p['problem']}" for p in problems]

    try:
        explanation = _ask_ai(problems)
    except Exception as error:
        # The veto is already decided, so an AI problem must not hide it.
        # Only the error type is kept, because the message may have private details.
        trace.append(
            f"rules: the AI call failed ({type(error).__name__}), using the code's reason"
        )
        explanation = reason
    else:
        invented = _not_in_problems(explanation, problems, data)
        if invented:
            trace.append(
                f"rules: the AI explanation mentions {', '.join(invented)}, which is not "
                "in the problems, using the code's reason"
            )
            explanation = reason

    return {
        "verdict": "VETO",
        "reason": reason,
        "problems": problems,
        "explanation": explanation,
        "destinations": destinations,
        "trace": trace,
    }


# ---------- Small internal helpers ----------


def _pieces(result: dict) -> list:
    """Split a tools.py result into its problems. tools.py joins them with "; "."""
    return [] if result["ok"] else result["reason"].split("; ")


def _documents_and_passport(
    traveler: dict, destination: str, data: dict, documents: list | None = None
) -> tuple:
    """Check one traveler with tools.doc_needed, and separate the two kinds of answer.

    Output: (passport problem or None, the documents that are still missing)
    """
    trip = data["scenario"]["trip"]
    first = tools.doc_needed(traveler, destination, trip, data, documents)
    missing = first["missing_documents"]
    if first["passport_ok"]:
        return None, missing
    # Ask again as if the missing documents were there, so the reason has only
    # the passport problem
    added = [{"doc_id": doc_id, "traveler_ids": [traveler["id"]]} for doc_id in missing]
    with_all = (documents or []) + added
    second = tools.doc_needed(traveler, destination, trip, data, with_all)
    return second["reason"], missing


def _check_destinations(data: dict, relaxes: list | None) -> dict:
    """Check every destination of the scenario for the whole group.

    Not allowed: tools.destination_ok fails, or a passport is not valid there
    (unless "passport" is in relaxes).
    """
    scenario = data["scenario"]
    check_passports = "passport" not in (relaxes or [])
    destinations = {}
    for code in scenario["destinations_allowed"]:
        problems = _pieces(tools.destination_ok(code, scenario, data, relaxes))
        # For an unknown destination doc_needed also says the passport is not ok,
        # but destination_ok already reports it, so nobody is "blocked" there
        known = code in data["rules.json"]["destinations"]
        required, blocked = [], []
        for traveler in scenario["travelers"]:
            passport, missing = _documents_and_passport(traveler, code, data)
            if passport and known:
                # Listed even when passports are relaxed, so the travel agent knows
                blocked.append(traveler["id"])
                if check_passports:
                    problems += passport.split("; ")
            required += missing
        problems = list(dict.fromkeys(problems))
        destinations[code] = {
            "allowed": not problems,
            "reason": "; ".join(problems) or "OK",
            "required_documents": list(dict.fromkeys(required)),
            "blocked_travelers": blocked,
        }
    return destinations


def _check_plan(plan: dict, data: dict, relaxes: list | None, allowed: list) -> list:
    """Check one plan. Return its problems, each one with a fix written by the code."""
    scenario = data["scenario"]
    trip = scenario["trip"]
    destination = plan.get("destination")
    problems = []

    def add(problem, fix):
        problems.append({"problem": problem, "fix": fix})

    if allowed:
        other_places = f"Choose one of the allowed destinations: {', '.join(allowed)}."
    else:
        other_places = NO_DESTINATION

    for piece in _pieces(tools.ids_exist(plan, data)):
        add(piece, "Use only IDs that exist in the data.")

    place = tools.destination_ok(destination, scenario, data, relaxes)
    for piece in _pieces(place):
        add(piece, other_places)
    # Without a known destination the other checks only repeat the same problem
    if destination not in data["rules.json"]["destinations"]:
        return problems

    # The plan's travelers. If the plan has no list, it is everyone.
    going = plan.get("traveler_ids") or [t["id"] for t in scenario["travelers"]]
    for traveler in scenario["travelers"]:
        if traveler["id"] not in going:
            continue
        passport, missing = _documents_and_passport(
            traveler, destination, data, plan.get("documents")
        )
        # Entry documents are still required when passports are relaxed
        if passport and "passport" not in (relaxes or []):
            add(passport, other_places)
        for doc_id in missing:
            add(
                f"{traveler['id']} is missing document {doc_id}",
                f"Add {doc_id} for {traveler['id']} to the plan's documents.",
            )

    # The options on the trip dates. The lists are empty if the destination is
    # not allowed, so then the fixes do not list options.
    options = tools.candidates(destination, scenario, data, relaxes)
    transport_fix = (
        f"Each traveler needs exactly 1 outbound ticket on {trip['start_date']} and "
        f"1 return ticket on {trip['end_date']}, on a day it runs."
    )
    if place["ok"]:
        transport_fix += (
            f" Options: outbound {', '.join(i['id'] for i in options['outbound']) or 'none'}, "
            f"return {', '.join(i['id'] for i in options['return']) or 'none'}."
        )
    for piece in _pieces(tools.transport_ok(plan, data)):
        add(piece, transport_fix)

    activities = {a["id"]: a for a in data["activities.json"]}
    open_on = {a["id"]: a["open_on"] for a in options["activities"]}

    def when_open(activity):
        """The fix for an activity at a wrong time: the trip days and hours it is open."""
        if not place["ok"]:
            return f"Fix the destination first, then check the hours of {activity['id']}."
        days = open_on.get(activity["id"])
        if not days:
            return f"{activity['id']} is not open on any trip day. Choose another activity."
        hours = ", ".join(f"{day} {start}-{end}" for day, (start, end) in days.items())
        return (
            f"Move {activity['id']} to a time when it is open, for at least "
            f"{activity['duration_min']} minutes. Open on the trip days: {hours}."
        )

    for day in plan.get("days") or []:
        date = day.get("date")
        for item in day.get("items") or []:
            activity = activities.get(item.get("activity_id"))
            if activity is None:
                continue  # ids_exist already reported it
            if activity["city"] != destination:
                add(
                    f"{activity['id']} is in {activity['city']}, not in {destination}",
                    f"Replace {activity['id']} with an activity in {destination}.",
                )
                continue
            # Dates like "2027-03-12" are in the right order also when compared as text
            if not isinstance(date, str) or not trip["start_date"] <= date <= trip["end_date"]:
                add(
                    f"{activity['id']} is on {date}, outside the trip "
                    f"({trip['start_date']} to {trip['end_date']})",
                    when_open(activity),
                )
                continue
            hours = tools.is_open(activity, date, item.get("start"), item.get("end"), data)
            for piece in _pieces(hours):
                add(piece, when_open(activity))
    return problems


def _ask_ai(problems: list) -> str:
    """Ask the AI to explain the problems in Hebrew. Its answer is not checked yet."""
    # ensure_ascii=False keeps Hebrew readable
    answer = llm.ask(
        json.dumps({"problems": problems}, ensure_ascii=False),
        system=PROMPT_FILE.read_text(encoding="utf-8"),
        agent="rules",
    )
    explanation = json.loads(llm.strip_fences(answer))["explanation"]
    if not isinstance(explanation, str) or not explanation.strip():
        raise ValueError("explanation is empty or not a text")
    return explanation.strip()


def _not_in_problems(explanation: str, problems: list, data: dict) -> list:
    """List the IDs, dates and hours in the explanation that are not in the problems.

    An empty list means the AI used only what it got.
    """
    given = json.dumps(problems, ensure_ascii=False)

    def clock(match):
        """Write 9:00 as 09:00, so both forms count as the same hour."""
        return f"{int(match.group(1)):02d}:{match.group(2)}"

    given_times = {clock(m) for m in TIME.finditer(given)}
    times = dict.fromkeys(clock(m) for m in TIME.finditer(explanation))
    invented = [time for time in times if time not in given_times]
    invented += [d for d in dict.fromkeys(DATE.findall(explanation)) if d not in given]

    # Every ID in the data. An ID counts only as a whole word, so that an ID that
    # ends in 1 is not found inside the same ID that ends in 10.
    item_files = ("transport.json", "hotels.json", "activities.json")
    ids = [item["id"] for name in item_files for item in data[name]]
    ids += list(data["rules.json"]["documents"]) + list(data["rules.json"]["destinations"])
    for id_ in ids:
        # Only English letters and digits count as part of a longer word. Hebrew adds
        # prefixes to an ID (a letter, with or without "-"), and it must be found then too.
        whole = re.compile(rf"(?<![A-Za-z0-9]){re.escape(id_)}(?![A-Za-z0-9])")
        if whole.search(explanation) and not whole.search(given):
            invented.append(id_)
    return invented
