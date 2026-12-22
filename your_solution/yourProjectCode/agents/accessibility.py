"""The accessibility agent: checks that every traveler can really do what the plan gives them.

Checks (all in code, with tools.py): everyone is in the plan, steps in activities
and hotels, diet, two activities at the same time, one bed every night, and the
arrival and departure times.
For a steps or diet problem the code lists the valid replacements, and the AI only
picks one from that list, with a short Hebrew reason. The AI never changes the verdict.

Run its test: python run_agent_test.py accessibility
"""

import json
import re
from pathlib import Path

import llm
import tools
from data_loader import load_all

PROMPT_FILE = Path(__file__).resolve().parents[1] / "prompts" / "accessibility.md"

# The category of meals in activities.json (tools.diet_ok uses the same one).
# A meal is replaced only with another meal.
FOOD = "food"

# Some tools.py checks give their details only inside the text of the reason.
# We read who, what and when from these texts to write an exact fix.
# If a text does not match (for example the wording in tools.py changed),
# the fix is more general, but nothing breaks.
NOT_IN_PLAN = re.compile(r"(?P<traveler>\S+) is not in the plan")
TOO_EARLY = re.compile(
    r"(?P<activity>\S+) starts (?P<date>\S+) \S+, but (?P<traveler>\S+) "
    r"is ready only at (?P<ready>\S+ \S+)"
)
TOO_LATE = re.compile(
    r"(?P<activity>\S+) ends (?P<date>\S+) \S+, but (?P<traveler>\S+) "
    r"must leave by (?P<leave>\S+ \S+)"
)
BEDS = re.compile(r"(?P<traveler>\S+) has (?P<count>\d+) beds on the night of (?P<night>\S+)")
CROWDED = re.compile(
    r"(?P<room>\S+) room in (?P<hotel>\S+) has (?P<people>\d+) people, "
    r"the maximum is (?P<max>\d+)"
)

# What the AI needs to know to choose a replacement
ACTIVITY_FIELDS = ["id", "name", "category", "price_pp", "quiet", "notes"]
HOTEL_FIELDS = ["id", "name", "stars", "quiet", "room_price_per_night", "notes"]
TRAVELER_FIELDS = ["id", "wishes", "notes"]


def accessibility(state: dict) -> dict:
    """Check that each traveler can take part in everything the plan gives them.

    Input: state with "scenario_id", "plan" (a trip_plan dict), and optional
        "relaxes" (alternative["relaxes"], passed to tools.everyone_ok and
        tools.candidates).
    Output: verdict ("OK" or "VETO"), trace.
        A VETO also has reason, problems [{"problem", "fix"}] and
        suggestions [{"change", "why"}]: one replacement for each steps or diet
        problem that has a valid replacement.

    Example: accessibility({"scenario_id": "<id>", "plan": plan})
        -> {"verdict": "VETO", "reason": "<hotel_id> has 24 steps, <traveler_id> can do 10",
            "problems": [...], "suggestions": [{"change": "Replace ... with ...",
            "why": "..."}], "trace": [...]}
    """
    data = load_all(state["scenario_id"])
    plan, relaxes = state["plan"], state.get("relaxes")
    options = tools.candidates(plan.get("destination"), data["scenario"], data, relaxes)

    swaps = _steps_and_diet(plan, data, options)
    problems = (
        _everyone(plan, data, relaxes)
        + [{"problem": swap["problem"], "fix": _swap_fix(swap)} for swap in swaps]
        + _overlaps(plan)
        + _beds(plan, data)
        + _timing(plan, data)
    )
    if not problems:
        return {
            "verdict": "OK",
            "trace": ["accessibility: OK, every traveler can do everything in the plan"],
        }

    reason = "; ".join(problem["problem"] for problem in problems)
    trace = [f"accessibility: VETO {problem['problem']}" for problem in problems]

    # Only the problems that have a list of replacements go to the AI
    to_pick = [swap for swap in swaps if swap["options"]]
    picks = {}
    if to_pick:
        try:
            picks = _ask_ai(to_pick, data)
        except Exception as error:
            # The veto is already decided, so an AI problem must not hide it.
            # Only the error type is kept, because the message may have private details.
            trace.append(
                f"accessibility: the AI call failed ({type(error).__name__}), "
                "the code picks the cheapest"
            )
    suggestions = []
    for number, swap in enumerate(to_pick, start=1):
        suggestion, note = _choose(swap, picks.get(number), data)
        suggestions.append(suggestion)
        if note:
            trace.append(f"accessibility: {note}")
        trace.append(f"accessibility: suggest {suggestion['change']}")

    return {
        "verdict": "VETO",
        "reason": reason,
        "problems": problems,
        "suggestions": suggestions,
        "trace": trace,
    }


# ---------- Small internal helpers ----------


def _pieces(result: dict) -> list:
    """Split a tools.py result into its problems. tools.py joins them with "; "."""
    return [] if result["ok"] else result["reason"].split("; ")


def _names(ids) -> str:
    """Write a list of IDs as "a, b, c"."""
    return ", ".join(ids)


def _everyone(plan: dict, data: dict, relaxes: list | None) -> list:
    """Problems from tools.everyone_ok: a traveler who is missing from the plan."""
    problems = []
    for piece in _pieces(tools.everyone_ok(plan, data, relaxes)):
        found = NOT_IN_PLAN.fullmatch(piece)
        if found:
            traveler = found["traveler"]
            fix = (
                f"Add {traveler} to the plan: to traveler_ids, to a ticket each way "
                "and to a room every night."
            )
        else:
            fix = "Use only the travelers of the scenario in traveler_ids."
        problems.append({"problem": piece, "fix": fix})
    return problems


def _steps_and_diet(plan: dict, data: dict, options: dict) -> list:
    """Find hotels and activities that some of their travelers cannot use.

    Each one is a "swap" dict: problem, kind ("hotel" or "activity"), old (the
    item), date (activities only), users (everyone who uses it), failing (who
    cannot), rooms (hotels only) and options (valid replacements, maybe empty).
    """
    travelers = {t["id"]: t for t in data["scenario"]["travelers"]}
    hotels = {h["id"]: h for h in data["hotels.json"]}
    activities = {a["id"]: a for a in data["activities.json"]}

    def fits(item, users, kind):
        """True if all the users can go there (steps, and diet for activities)."""
        for traveler_id in users:
            if not tools.steps_ok(item, travelers[traveler_id], data)["ok"]:
                return False
            # Hotels have no category, so only activities are checked for diet
            if kind != "activity":
                continue
            if not tools.diet_ok(item, travelers[traveler_id], data)["ok"]:
                return False
        return True

    def problems_of(item, users, kind):
        """The reasons why some users cannot go there, and who they are."""
        reasons, failing = [], []
        for traveler_id in users:
            checks = [tools.steps_ok(item, travelers[traveler_id], data)]
            if kind == "activity":
                checks.append(tools.diet_ok(item, travelers[traveler_id], data))
            bad = [check["reason"] for check in checks if not check["ok"]]
            if bad:
                reasons += bad
                failing.append(traveler_id)
        return reasons, failing

    swaps = []
    for stay in plan.get("lodging") or []:
        hotel = hotels.get(stay.get("hotel_id"))
        if hotel is None:
            continue  # an unknown ID: the rules agent reports it
        rooms = stay.get("rooms") or []
        users = [t for room in rooms for t in room.get("traveler_ids") or [] if t in travelers]
        reasons, failing = problems_of(hotel, users, "hotel")
        if failing:
            swaps.append({
                "problem": "; ".join(reasons),
                "kind": "hotel",
                "old": hotel,
                "date": None,
                "users": users,
                "failing": failing,
                "rooms": [room.get("room_type") for room in rooms],
                "options": [
                    h for h in options["hotels"]
                    if h["id"] != hotel["id"] and fits(h, users, "hotel")
                ],
            })

    for day in plan.get("days") or []:
        date = day.get("date")
        for item in day.get("items") or []:
            activity = activities.get(item.get("activity_id"))
            if activity is None:
                continue  # an unknown ID: the rules agent reports it
            users = [t for t in item.get("traveler_ids") or [] if t in travelers]
            reasons, failing = problems_of(activity, users, "activity")
            if not failing:
                continue
            # What these travelers already do on that day, so it is not offered again
            planned = {
                other.get("activity_id")
                for other in day.get("items") or []
                if set(other.get("traveler_ids") or []) & set(users)
            }
            valid = [
                a for a in options["activities"]
                if date in a["open_on"] and a["id"] not in planned and fits(a, users, "activity")
            ]
            same_kind = [a for a in valid if a["category"] == activity["category"]]
            # A meal is replaced only with a meal. Other activities can become
            # any kind of activity, if nothing of the same kind fits.
            if same_kind or activity["category"] == FOOD:
                valid = same_kind
            swaps.append({
                "problem": "; ".join(reasons),
                "kind": "activity",
                "old": activity,
                "date": date,
                "users": users,
                "failing": failing,
                "rooms": [],
                "options": valid,
            })
    return swaps


def _swap_fix(swap: dict) -> str:
    """The fix for a steps or diet problem, written by the code."""
    old, failing, users = swap["old"]["id"], _names(swap["failing"]), _names(swap["users"])
    ids = _names(option["id"] for option in swap["options"])
    if swap["kind"] == "hotel":
        if ids:
            return f"Replace {old} with one of: {ids} (they fit {users})."
        return (
            f"No other hotel fits all of {users}. "
            f"Choose another hotel for {failing}, in a separate room."
        )
    date = swap["date"]
    if ids:
        return (
            f"Replace {old} on {date} with one of: {ids} (they fit {users} and are open "
            f"that day). Or remove {failing} from {old} on {date}."
        )
    return f"No activity fits {users} on {date}. Remove {failing} from {old} on {date}."


def _overlaps(plan: dict) -> list:
    """Problems from tools.overlaps: a traveler in two activities at the same time."""
    result = tools.overlaps(plan)
    problems, handled = [], set()
    for conflict in result["conflicts"]:
        traveler, date = conflict["traveler_id"], conflict["date"]
        first_id, second_id = conflict["activity_ids"]
        # The same text that tools.overlaps writes, so it is not added twice below
        text = f"{traveler} is in {first_id} and {second_id} at the same time on {date}"
        handled.add(text)
        # The planned times of the two activities, to say when the later one can start.
        # (hours, minutes) numbers sort right also when a time is written as 9:00.
        times = sorted(
            (_clock(item.get("start")), item.get("end"), item.get("activity_id"))
            for day in plan.get("days") or []
            if day.get("date") == date
            for item in day.get("items") or []
            if item.get("activity_id") in (first_id, second_id)
            and traveler in (item.get("traveler_ids") or [])
            and _clock(item.get("start")) and _clock(item.get("end"))
        )
        fix = f"Remove {traveler} from {first_id} or from {second_id} on {date}"
        if len(times) >= 2:
            (_, first_end, earlier), (_, _, later) = times[0], times[1]
            fix += f", or move {later} for {traveler} to start at {first_end} or later"
            fix += f" (when {earlier} ends)"
        problems.append({"problem": text, "fix": fix + "."})

    for piece in _pieces(result):
        if piece not in handled:  # for example a time that is not valid
            problems.append({"problem": piece, "fix": "Write start and end as HH:MM."})
    return problems


def _clock(text) -> tuple | None:
    """Read "HH:MM" as (hours, minutes), or None if it is not a time."""
    found = re.fullmatch(r"(\d{1,2}):(\d{2})", text) if isinstance(text, str) else None
    return (int(found[1]), int(found[2])) if found else None


def _beds(plan: dict, data: dict) -> list:
    """Problems from tools.beds_ok: no bed, two beds, or too many people in a room."""
    problems = []
    for piece in _pieces(tools.beds_ok(plan, data)):
        beds, crowded = BEDS.fullmatch(piece), CROWDED.fullmatch(piece)
        if beds and beds["count"] == "0":
            traveler, night = beds["traveler"], beds["night"]
            fix = (
                f"Give {traveler} a room for the night of {night}: a stay with check_in "
                f"on or before {night} and check_out after it."
            )
        elif beds:
            traveler, night = beds["traveler"], beds["night"]
            fix = f"Keep {traveler} in only one room on the night of {night}."
        elif crowded:
            extra = int(crowded["people"]) - int(crowded["max"])
            fix = (
                f"Move {extra} of the people in the {crowded['room']} room in "
                f"{crowded['hotel']} to another room. The maximum is {crowded['max']}."
            )
        else:
            fix = "Fix the lodging: each traveler needs exactly one bed every night."
        problems.append({"problem": piece, "fix": fix})
    return problems


def _timing(plan: dict, data: dict) -> list:
    """Problems from tools.timing_ok: an activity before arrival or after departure."""
    problems = []
    for piece in _pieces(tools.timing_ok(plan, data)):
        early, late = TOO_EARLY.fullmatch(piece), TOO_LATE.fullmatch(piece)
        if early:
            fix = (
                f"Move {early['activity']} for {early['traveler']} on {early['date']} to "
                f"start at {early['ready']} or later, or remove {early['traveler']} from it."
            )
        elif late:
            fix = (
                f"Move {late['activity']} for {late['traveler']} on {late['date']} to "
                f"end by {late['leave']} or earlier, or remove {late['traveler']} from it."
            )
        else:
            # For example an unknown transport ID, which the rules agent reports
            fix = "Fix the transport and the destination first, then the times can be checked."
        problems.append({"problem": piece, "fix": fix})
    return problems


def _ask_ai(swaps: list, data: dict) -> dict:
    """Ask the AI to pick one replacement for each problem.

    Output: {problem number: {"id", "why"}}, not checked yet.
    """
    def pick(item, fields):
        return {field: item[field] for field in fields if field in item}

    question = {
        "travelers": [pick(t, TRAVELER_FIELDS) for t in data["scenario"]["travelers"]],
        "problems": [],
    }
    for number, swap in enumerate(swaps, start=1):
        fields = HOTEL_FIELDS if swap["kind"] == "hotel" else ACTIVITY_FIELDS
        entry = {
            "number": number,
            "problem": swap["problem"],
            "replace": pick(swap["old"], fields),
            "for_travelers": swap["users"],
            "options": [pick(option, fields) for option in swap["options"]],
        }
        if swap["date"]:
            entry["date"] = swap["date"]
            # The real hours on that date, from tools.candidates
            for option, shown in zip(swap["options"], entry["options"]):
                shown["open_that_day"] = option["open_on"][swap["date"]]
        question["problems"].append(entry)

    # ensure_ascii=False keeps Hebrew readable
    answer = llm.ask(
        json.dumps(question, ensure_ascii=False),
        system=PROMPT_FILE.read_text(encoding="utf-8"),
        agent="accessibility",
    )
    picks = json.loads(llm.strip_fences(answer))["picks"]
    if not isinstance(picks, list):
        raise ValueError("picks is not a list")
    result = {}
    for one in picks:
        if isinstance(one, dict) and str(one.get("number", "")).isdigit():
            result[int(one["number"])] = one
    return result


def _price(option: dict, swap: dict) -> float:
    """What an option costs: price_pp for an activity, the same rooms for a hotel."""
    if swap["kind"] == "activity":
        return option["price_pp"]
    prices = option["room_price_per_night"]
    # A room type that the hotel does not have makes it the most expensive
    return sum(prices.get(room_type, float("inf")) for room_type in swap["rooms"])


def _choose(swap: dict, pick: dict | None, data: dict) -> tuple:
    """Check the AI's pick for one problem, or pick the cheapest option.

    The ID must be in this problem's list. The reason must have no numbers and
    no IDs except the old and the new one, so the AI cannot invent facts.

    Output: (suggestion {"change", "why"}, a note for the trace or None)
    """
    old = swap["old"]["id"]
    allowed = {option["id"]: option for option in swap["options"]}
    note = None

    new = pick.get("id") if pick else None
    if isinstance(new, str) and new in allowed:
        why = pick.get("why")
        problem = _bad_reason(why, {old, new}, data)
        if problem:
            note = f"the AI's reason for {new} was not used ({problem})"
            why = f"Fits all of {_names(swap['users'])}."
    else:
        new = min(swap["options"], key=lambda option: _price(option, swap))["id"]
        note = f"the AI did not pick a valid replacement for {old}, the code picked the cheapest"
        why = f"The cheapest option that fits all of {_names(swap['users'])}."

    if swap["kind"] == "hotel":
        change = f"Replace {old} with {new} for {_names(swap['users'])}"
    else:
        change = f"Replace {old} with {new} on {swap['date']}"
    return {"change": change, "why": why.strip()}, note


def _bad_reason(why, allowed_ids: set, data: dict) -> str | None:
    """Say what is wrong with the AI's reason, or None if it can be used."""
    if not isinstance(why, str) or not why.strip():
        return "it is empty"
    # An ID counts only as a whole word, so that an ID that ends in 1 is not
    # found inside the same ID that ends in 10
    item_files = ("transport.json", "hotels.json", "activities.json")
    text = why
    for id_ in (item["id"] for name in item_files for item in data[name]):
        # Only English letters and digits count as part of a longer word. Hebrew adds
        # prefixes to an ID (a letter, with or without "-"), and it must be found then too.
        whole = re.compile(rf"(?<![A-Za-z0-9]){re.escape(id_)}(?![A-Za-z0-9])")
        if whole.search(text):
            if id_ not in allowed_ids:
                return f"it mentions {id_}"
            text = whole.sub("", text)  # the allowed IDs have digits too
    if re.search(r"\d", text):
        return "it has numbers"
    return None
