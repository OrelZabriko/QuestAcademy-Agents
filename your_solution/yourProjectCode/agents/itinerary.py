"""The itinerary agent: builds the whole trip, and fixes it after a veto.

The code prepares the options (only real items, who can use them, when each
activity can start on each date, and what a room costs for the whole stay). The AI
chooses from them, and the code checks the structure and the IDs.
The code also does everything that has an exact answer: when each activity ends,
activities that a traveler got twice, documents and costs.
This agent has no veto. The other agents check if the plan is good.

Run its test: python run_agent_test.py itinerary
Then check the plan: python check_plan.py itinerary
"""

import json
import re
from datetime import date as Date
from datetime import timedelta
from pathlib import Path

import llm
import tools
from data_loader import load_all

PROMPT_FILE = Path(__file__).resolve().parents[1] / "prompts" / "itinerary.md"

# One normal call, and one more with the exact errors if the answer is not valid
MAX_ATTEMPTS = 2

DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")

# The category of meals in activities.json. Only meals may repeat for a traveler.
FOOD = "food"

# What the AI needs to know to choose
TRAVELER_FIELDS = [
    "id", "name", "wishes", "notes", "max_steps", "dietary", "personal_budget_ils",
]
TRANSPORT_FIELDS = ["id", "name", "mode", "depart", "arrive", "price_pp"]
HOTEL_FIELDS = ["id", "name", "stars", "quiet", "whole_stay_prices", "notes"]
ACTIVITY_FIELDS = ["id", "name", "category", "price_pp", "duration_min", "quiet", "notes"]

# The parts of the plan that come from the AI
TICKET_FIELDS = ["transport_id", "date", "traveler_ids"]
STAY_FIELDS = ["hotel_id", "check_in", "check_out"]
ROOM_FIELDS = ["room_type", "traveler_ids"]
TRADEOFF_TEXTS = ["issue", "decision", "reason"]


def itinerary(state: dict) -> dict:
    """Build a trip plan, or fix the previous one.

    Input: state with "scenario_id" and "destinations" (the codes it may choose
        from, usually the ones the rules agent allowed). Optional:
        "traveler_ids" (default: everyone) and "relaxes", for an alternative.
        "previous_plan" and "feedback", for a fix round. feedback is a list of
        {"agent", "reason", "problems", "suggestions"} from the checkers.
    Output: plan (a trip_plan dict) and trace.
        If there is no valid plan, plan is None and there is also "error".
        A plan here has the right structure and real IDs, and each activity is
        open on its date. It can still break a rule or a budget: the other
        agents check that (start hours, ticket times, beds, costs and so on).

    Example: itinerary({"scenario_id": "<id>", "destinations": ["<code>"]})
        -> {"plan": {"scenario_id": "<id>", "status": "feasible", ...},
            "trace": ["itinerary: ..."]}
    """
    data = load_all(state["scenario_id"])
    everyone = [t["id"] for t in data["scenario"]["travelers"]]
    going = state.get("traveler_ids") or everyone
    trace = []

    unknown = [t for t in going if t not in everyone]
    if unknown:
        return _failed(f"unknown travelers: {', '.join(map(str, unknown))}", trace)

    options = {}
    for code in dict.fromkeys(state["destinations"]):  # without duplicates
        place, problem = _options(code, going, data, state.get("relaxes"))
        if problem:
            trace.append(f"itinerary: {code} cannot be used: {problem}")
        else:
            options[code] = place
    if not options:
        return _failed("there is no destination to choose from", trace)
    trace.append(f"itinerary: choosing from {', '.join(options)}")

    question = _question(state, options, going, data)
    if "feedback" in question:
        trace.append(f"itinerary: fix round, {len(question['feedback'])} agents gave feedback")

    errors = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            text = _ask_ai(question)
        except Exception as error:
            # Only the error type is kept, because the message may have private details
            errors = [f"the AI call failed ({type(error).__name__})"]
            trace.append(f"itinerary: attempt {attempt}: {errors[0]}")
            continue

        plan, notes, errors = _read_answer(text, options, going, data)
        if not errors:
            trace += [f"itinerary: {note}" for note in notes]
            trace.append(
                f"itinerary: plan to {plan['destination']}, total {plan['budget']['total']}"
            )
            return {"plan": plan, "trace": trace}
        trace.append(f"itinerary: attempt {attempt} is not valid: {'; '.join(errors)}")
        # The next attempt gets the same question, with what was wrong
        question = {**question, "your_last_answer": text, "errors": errors}

    return _failed("; ".join(errors), trace)


# ---------- Small internal helpers ----------


def _failed(error: str, trace: list) -> dict:
    """The answer when there is no valid plan."""
    return {"plan": None, "error": error, "trace": [*trace, f"itinerary: no plan: {error}"]}


def _pick(item: dict, fields: list) -> dict:
    """Keep only some of the fields of an item."""
    return {field: item[field] for field in fields if field in item}


def _trip_dates(data: dict) -> list:
    """All the dates of the trip, from the first to the last."""
    trip = data["scenario"]["trip"]
    first, last = Date.fromisoformat(trip["start_date"]), Date.fromisoformat(trip["end_date"])
    return [(first + timedelta(days=n)).isoformat() for n in range((last - first).days + 1)]


def _shift(clock: str, minutes: int) -> str:
    """Add minutes to "HH:MM". Use a negative number to go back.

    The result can be after 23:59 (like "25:30") or before 00:00 (like "-1:30").
    Both still compare correctly as text with a normal hour.
    """
    hours, mins = clock.split(":")
    hour, minute = divmod(int(hours) * 60 + int(mins) + minutes, 60)
    return f"{hour:02d}:{minute:02d}"


def _whole_stay_prices(hotel: dict, data: dict) -> dict:
    """What each room type costs for all the nights of the trip.

    Output: {room type: {"room", "per_person_when_full"}}
    """
    nights = len(_trip_dates(data)) - 1
    prices = {}
    for room_type, night_price in hotel["room_price_per_night"].items():
        room = night_price * nights
        people = data["rules.json"]["room_types"][room_type]
        prices[room_type] = {"room": room, "per_person_when_full": round(room / people, 2)}
    return prices


def _by_date(activities: list, outbound: list, return_: list, data: dict) -> dict:
    """List for each trip date the activities that can be done on it.

    Each one gets earliest_start and latest_start, so that all of duration_min
    fits in the opening hours. On the first and the last date the times also fit
    the best ticket: the first arrival and the last departure. An activity that
    no ticket allows is left out.
    """
    dates = _trip_dates(data)
    first_ready = min(ticket["ready_at"] for ticket in outbound)
    last_leave = max(ticket["leave_by"] for ticket in return_)
    result = {date: [] for date in dates}
    for activity in activities:
        for date, (opens, closes) in activity["open_on"].items():
            # Hours like "09:00" are in the right order also when compared as text
            earliest = max(opens, first_ready) if date == dates[0] else opens
            closes = min(closes, last_leave) if date == dates[-1] else closes
            latest = _shift(closes, -activity["duration_min"])
            if earliest <= latest:
                result[date].append({
                    **_pick(activity, [*ACTIVITY_FIELDS, "can_use"]),
                    "earliest_start": earliest,
                    "latest_start": latest,
                })
    return result


def _documents(destination: str, going: list, data: dict) -> list:
    """The entry documents that the travelers need, in the trip_plan format."""
    scenario = data["scenario"]
    needed = {}  # doc_id -> the travelers who need it
    for traveler in scenario["travelers"]:
        if traveler["id"] in going:
            check = tools.doc_needed(traveler, destination, scenario["trip"], data)
            for doc_id in check["missing_documents"]:
                needed.setdefault(doc_id, []).append(traveler["id"])
    return [{"doc_id": doc_id, "traveler_ids": ids} for doc_id, ids in needed.items()]


def _options(code: str, going: list, data: dict, relaxes: list | None) -> tuple:
    """Prepare everything the AI may choose from in one destination.

    Output: (options, None), or (None, why this destination cannot be used)
    """
    found = tools.candidates(code, data["scenario"], data, relaxes)
    if not found["ok"]:
        return None, found["reason"]

    rules = data["rules.json"]
    travelers = [t for t in data["scenario"]["travelers"] if t["id"] in going]

    def tickets(direction, time_field):
        """The tickets, each one with the time it lets travelers start or makes them stop."""
        result = []
        for item in found[direction]:
            times = tools.city_time(item, data)
            if times["ok"]:
                result.append({**_pick(item, TRANSPORT_FIELDS), time_field: times[time_field]})
        return result

    def places(items, fields, checks):
        """The hotels or activities, each one with the travelers who can use it."""
        result = []
        for item in items:
            can_use = [t["id"] for t in travelers if all(c(item, t, data)["ok"] for c in checks)]
            if can_use:
                result.append({**_pick(item, fields), "can_use": can_use})
        return result

    documents = [
        {"doc_id": entry["doc_id"], "price_pp": rules["documents"][entry["doc_id"]]["fee_pp_ils"]}
        for entry in _documents(code, going, data)
    ]
    daily = rules["destinations"][code]["local_transport_pp_per_day"]
    outbound, return_ = tickets("outbound", "ready_at"), tickets("return", "leave_by")
    # Hotels have no diet to check
    hotels = [{**h, "whole_stay_prices": _whole_stay_prices(h, data)} for h in found["hotels"]]
    hotels = places(hotels, HOTEL_FIELDS, [tools.steps_ok])
    activities = places(
        found["activities"], [*ACTIVITY_FIELDS, "open_on"], [tools.steps_ok, tools.diet_ok]
    )
    by_date = _by_date(activities, outbound, return_, data) if outbound and return_ else {}
    options = {
        "name": rules["destinations"][code]["name"],
        "required_documents": documents,
        "local_transport_pp_per_day": daily,
        # Calculated here, so the AI has less math to do
        "fixed_cost_pp": sum(d["price_pp"] for d in documents) + daily * len(_trip_dates(data)),
        "outbound": outbound,
        "return": return_,
        "hotels": hotels,
        "activities_by_date": by_date,
    }
    needed = {
        "outbound": outbound, "return": return_, "hotels": hotels,
        "activities": any(by_date.values()),
    }
    empty = [name for name, items in needed.items() if not items]
    if empty:
        return None, f"no {', '.join(empty)} that these travelers can use"
    return options, None


def _question(state: dict, options: dict, going: list, data: dict) -> dict:
    """Everything the AI gets, except the errors of an earlier attempt."""
    scenario = data["scenario"]
    dates = _trip_dates(data)
    question = {
        "trip": {"first_date": dates[0], "last_date": dates[-1], "dates": dates},
        "group_budget_ils": scenario["group_budget_ils"],
        "travelers": [
            _pick(t, TRAVELER_FIELDS) for t in scenario["travelers"] if t["id"] in going
        ],
        "relaxes": state.get("relaxes") or [],
        "room_types": data["rules.json"]["room_types"],
        "destinations": options,
    }
    previous = state.get("previous_plan")
    if previous:
        cost = tools.plan_cost(previous, data)
        parts = ["destination", "transport", "lodging", "days", "tradeoffs"]
        question["previous_plan"] = _pick(previous, parts)
        question["previous_cost"] = _pick(cost, ["total", "by_category", "per_traveler"])
        if cost["ok"] and "budget" not in question["relaxes"]:
            question["must_save"] = _must_save(cost, going, scenario)
        question["feedback"] = state.get("feedback") or []
    return question


def _must_save(cost: dict, going: list, scenario: dict) -> dict:
    """How much the previous plan is over each budget. 0 = it is inside the budget.

    Only travelers with a personal budget are listed.
    """
    def over(amount, limit):
        return max(0, round(amount - limit, 2))

    return {
        "group": over(cost["total"], scenario["group_budget_ils"]),
        "travelers": {
            t["id"]: over(cost["per_traveler"].get(t["id"], 0), t["personal_budget_ils"])
            for t in scenario["travelers"]
            if t["id"] in going and t["personal_budget_ils"] is not None
        },
    }


def _ask_ai(question: dict) -> str:
    """Ask the AI for a plan. Its answer is not checked yet."""
    # ensure_ascii=False keeps Hebrew readable
    return llm.ask(
        json.dumps(question, ensure_ascii=False),
        system=PROMPT_FILE.read_text(encoding="utf-8"),
        agent="itinerary",
    )


def _read_answer(text: str, options: dict, going: list, data: dict) -> tuple:
    """Turn the AI's text into a full plan, if it is valid.

    Output: (plan or None, notes for the trace, errors)
    """
    try:
        answer = json.loads(llm.strip_fences(text))
    except json.JSONDecodeError as error:
        return None, [], [f"the answer is not valid JSON ({error})"]
    errors = _structure_errors(answer, options, going)
    if errors:
        return None, [], errors

    durations = {a["id"]: a["duration_min"] for a in data["activities.json"]}

    def planned_item(item):
        """One activity of the plan. The end is calculated here, not by the AI."""
        activity_id, start = item["activity_id"], item["start"]
        return {
            "activity_id": activity_id,
            "start": start,
            "end": _shift(start, durations[activity_id]),
            "traveler_ids": item["traveler_ids"],
        }

    # Copy only the fields we know, so nothing else from the AI gets into the plan
    plan = {
        "scenario_id": data["scenario"]["scenario_id"],
        "status": "feasible",
        "destination": answer["destination"],
        "traveler_ids": list(going),
        "transport": [_pick(ticket, TICKET_FIELDS) for ticket in answer["transport"]],
        "lodging": [
            {**_pick(stay, STAY_FIELDS), "rooms": [_pick(r, ROOM_FIELDS) for r in stay["rooms"]]}
            for stay in answer["lodging"]
        ],
        "days": [
            {"date": day["date"], "items": [planned_item(item) for item in day["items"]]}
            for day in answer["days"]
        ],
        "documents": _documents(answer["destination"], going, data),
    }
    # Before the cost, because a removed activity is not paid for
    notes = _remove_repeats(plan, data)
    # plan_cost also finds a room type that does not exist, bad hotel dates and so on
    cost = tools.plan_cost(plan, data)
    if not cost["ok"]:
        return None, [], cost["reason"].split("; ")

    plan["tradeoffs"], dropped = _good_tradeoffs(answer.get("tradeoffs"), data)
    notes += dropped
    plan["budget"] = {"total": cost["total"], "by_category": cost["by_category"]}

    planned = {day["date"] for day in plan["days"] if day["items"]}
    notes += [f"no activities on {day}" for day in _trip_dates(data) if day not in planned]
    return plan, notes, []


def _remove_repeats(plan: dict, data: dict) -> list:
    """Remove a traveler from an activity they already do earlier in the trip.

    Meals may repeat. An activity that nobody is left in is removed. It changes
    the plan itself.

    Output: notes for the trace: one line for everything that was removed, or none.
    """
    meals = {a["id"] for a in data["activities.json"] if a["category"] == FOOD}
    done = set()  # (traveler, activity) pairs that are already in the trip
    removed = []
    # In order of time, so the later one is removed also if the AI mixed the order
    for day in sorted(plan["days"], key=lambda day: day["date"]):
        for item in sorted(day["items"], key=lambda item: item["start"]):
            activity_id = item["activity_id"]
            if activity_id in meals:
                continue
            staying, repeating = [], []
            for traveler_id in item["traveler_ids"]:
                repeats = (traveler_id, activity_id) in done
                (repeating if repeats else staying).append(traveler_id)
                done.add((traveler_id, activity_id))
            item["traveler_ids"] = staying
            if repeating:
                removed.append(f"{activity_id} on {day['date']} ({', '.join(repeating)})")
    for day in plan["days"]:
        day["items"] = [item for item in day["items"] if item["traveler_ids"]]
    return [f"removed repeated activities: {'; '.join(removed)}"] if removed else []


def _structure_errors(answer, options: dict, going: list) -> list:
    """List everything that is wrong in the structure and in the IDs.

    An activity must be in the options of its date, so a closed day is an error
    here. It does not check if the plan is good (start hours, ticket times, beds,
    budget...). The other agents do that.
    """
    if not isinstance(answer, dict):
        return ["the answer must be one JSON object"]
    destination = answer.get("destination")
    if not isinstance(destination, str) or destination not in options:
        return [f"destination must be one of: {', '.join(options)}"]

    place = options[destination]
    real_ids = {
        "transport_id": {item["id"] for item in place["outbound"] + place["return"]},
        "hotel_id": {item["id"] for item in place["hotels"]},
    }
    # date -> {activity ID: its duration}
    on_date = {
        date: {item["id"]: item["duration_min"] for item in items}
        for date, items in place["activities_by_date"].items()
    }
    errors = []

    def entries(holder, name, where="", can_be_empty=False):
        """The dicts in a list, each one with a label for the errors, like "days 2"."""
        items = holder.get(name)
        if not isinstance(items, list) or not (items or can_be_empty):
            errors.append(f"{where}{name} must be a list" + ("" if can_be_empty else " with items"))
            return []
        good = []
        for number, item in enumerate(items, start=1):
            label = f"{where}{name} {number}"
            if isinstance(item, dict):
                good.append((label, item))
            else:
                errors.append(f"{label} must be an object")
        return good

    def check_id(label, item, field):
        value = item.get(field)
        if not isinstance(value, str) or value not in real_ids[field]:
            errors.append(f"{label}: {field} {value!r} is not in the options of {destination}")

    def check_text(label, item, field, pattern, form):
        value = item.get(field)
        if not isinstance(value, str) or not pattern.fullmatch(value):
            errors.append(f"{label}: {field} must be written as {form}")
            return False
        return True

    def check_activity(label, item, date):
        """The activity must be possible on this date, and end before midnight."""
        good_start = check_text(label, item, "start", TIME, "HH:MM")
        value = item.get("activity_id")
        if isinstance(value, str) and value in on_date[date]:
            if good_start and _shift(item["start"], on_date[date][value]) > "23:59":
                errors.append(f"{label}: {value} starts too late, it ends after midnight")
            return
        problem = f"{label}: activity_id {value!r} is not in the options of {date}"
        other_dates = [d for d, ids in on_date.items() if isinstance(value, str) and value in ids]
        if other_dates:
            problem += f" (it is possible only on {', '.join(other_dates)})"
        errors.append(problem)

    def check_travelers(label, item):
        ids = item.get("traveler_ids")
        if not isinstance(ids, list) or not ids:
            errors.append(f"{label}: traveler_ids must be a list with travelers")
            return
        for traveler_id in ids:
            if traveler_id not in going:
                errors.append(f"{label}: {traveler_id!r} is not a traveler of this trip")

    for label, ticket in entries(answer, "transport"):
        check_id(label, ticket, "transport_id")
        check_text(label, ticket, "date", DATE, "YYYY-MM-DD")
        check_travelers(label, ticket)

    for label, stay in entries(answer, "lodging"):
        check_id(label, stay, "hotel_id")
        check_text(label, stay, "check_in", DATE, "YYYY-MM-DD")
        check_text(label, stay, "check_out", DATE, "YYYY-MM-DD")
        for room_label, room in entries(stay, "rooms", f"{label}, "):
            if not isinstance(room.get("room_type"), str):
                errors.append(f"{room_label}: room_type must be a text")
            check_travelers(room_label, room)

    for label, day in entries(answer, "days"):
        date = day.get("date")
        known_date = isinstance(date, str) and date in on_date
        if not known_date:
            errors.append(f"{label}: date must be one of: {', '.join(on_date)}")
        for item_label, item in entries(day, "items", f"{label}, ", can_be_empty=True):
            if known_date:
                check_activity(item_label, item, date)
            check_travelers(item_label, item)
    return errors


def _good_tradeoffs(tradeoffs, data: dict) -> tuple:
    """Keep only the tradeoffs with a real traveler and a text without numbers or IDs.

    A bad tradeoff is dropped and not sent back to the AI, because the plan
    itself is fine without it.

    Output: (good tradeoffs, notes for the trace)
    """
    if tradeoffs is None:
        return [], []
    if not isinstance(tradeoffs, list):
        return [], ["dropped the tradeoffs: they are not a list"]

    rules = data["rules.json"]
    travelers = [t["id"] for t in data["scenario"]["travelers"]]
    item_files = ("transport.json", "hotels.json", "activities.json")
    ids = [item["id"] for name in item_files for item in data[name]]
    ids += [*travelers, *rules["destinations"], *rules["documents"]]
    # Only English letters and digits count as part of a longer word. Hebrew adds
    # prefixes to an ID (a letter, with or without "-"), and it must be found then too.
    any_id = re.compile(
        rf"(?<![A-Za-z0-9])(?:{'|'.join(map(re.escape, ids))})(?![A-Za-z0-9])"
    )

    def problem_in(tradeoff):
        if not isinstance(tradeoff, dict):
            return "it is not an object"
        if tradeoff.get("traveler_id") not in travelers:
            return "traveler_id is not real"
        for field in TRADEOFF_TEXTS:
            text = tradeoff.get(field)
            if not isinstance(text, str) or not text.strip():
                return f"{field} is empty"
            if any_id.search(text):
                return f"{field} has an ID"
            if re.search(r"\d", text):
                return f"{field} has numbers"
        return None

    good, notes = [], []
    for number, tradeoff in enumerate(tradeoffs, start=1):
        problem = problem_in(tradeoff)
        if problem:
            notes.append(f"dropped tradeoff {number}: {problem}")
        else:
            good.append(_pick(tradeoff, ["traveler_id", *TRADEOFF_TEXTS]))
    return good, notes
