"""Helper functions the agents use to check facts in plain code (no AI calls).

Words used in this file:
- data: the dict returned by data_loader.load_all(scenario_id)
- plan: a trip_plan dict (see trip_plan.schema.json)
- traveler / activity: one full dict from the data, not only its ID

Checks return {"ok": bool, "reason": str}, sometimes with extra fields.
"reason" is "OK" when everything is fine, or a list of all the problems found.

Run a demo: python tools.py [scenario_id]
"""

import calendar
import json
import sys
from datetime import date as Date
from datetime import timedelta

from data_loader import SCENARIOS_DIR, load_all

# Same order as Python's date.weekday(): Monday is 0
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

# The output format asks for at least 2 alternatives when a trip is infeasible
MIN_ALTERNATIVES = 2


# ---------- Small internal helpers ----------


def _result(problems: list, **extra) -> dict:
    """Build the standard answer: ok is True only when there are no problems."""
    return {"ok": not problems, "reason": "; ".join(problems) or "OK", **extra}


def _by_id(items: list) -> dict:
    """Turn a list of items into {id: item}, for quick lookup."""
    return {item["id"]: item for item in items}


def _to_date(text) -> Date | None:
    """Read "YYYY-MM-DD". Return None if it is not a valid date."""
    try:
        return Date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _to_minutes(text) -> int | None:
    """Turn "HH:MM" into minutes since midnight. Return None if not valid."""
    try:
        hours, minutes = (int(part) for part in text.split(":"))
    except (AttributeError, ValueError):
        return None
    return hours * 60 + minutes if 0 <= hours < 24 and 0 <= minutes < 60 else None


def _to_clock(minutes: int) -> str:
    """Turn minutes since midnight back into "HH:MM"."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _add_months(day: Date, months: int) -> Date:
    """Add months to a date. Jan 31 + 1 month gives the last day of February."""
    years, month_index = divmod(day.month - 1 + months, 12)
    year, month = day.year + years, month_index + 1
    last_day = calendar.monthrange(year, month)[1]
    return Date(year, month, min(day.day, last_day))


def _nights(first: Date, last: Date) -> list:
    """List the nights between two dates. The last date is not a night."""
    return [first + timedelta(days=n) for n in range((last - first).days)]


def _plan_travelers(plan: dict, data: dict) -> list:
    """IDs of the travelers in the plan. If the plan has no list, it is everyone."""
    return plan.get("traveler_ids") or [t["id"] for t in data["scenario"]["travelers"]]


def _hours_on(activity: dict, day: Date) -> tuple | None:
    """Opening and closing time on this date, or None if closed that weekday."""
    weekday = WEEKDAYS[day.weekday()]
    if weekday not in activity["days"]:
        return None
    # Some weekdays have special hours, for example an early closing on Friday
    override = activity.get("hours_override", {}).get(weekday)
    return tuple(override) if override else (activity["open"], activity["close"])


# ---------- Functions for the agents ----------


def plan_cost(plan: dict, data: dict) -> dict:
    """Calculate the exact cost of a plan, using prices from the data only.

    Input: plan, data.
    Output: total, by_category, per_traveler, and also ok + reason.
        ok is False if something could not be priced (for example an unknown ID).
        Then the total is too low, so do not trust it.
        ok does NOT mean the plan is inside the budget. Compare that separately.
    Note: by_category also has local_transport (a daily price in rules.json),
        because the official validator counts it in the total.

    Example: plan_cost(plan, data)
        -> {"ok": True, "reason": "OK", "total": 1000, "by_category": {...},
            "per_traveler": {"<traveler_id>": 500, ...}}
    """
    rules = data["rules.json"]
    transport = _by_id(data["transport.json"])
    hotels = _by_id(data["hotels.json"])
    activities = _by_id(data["activities.json"])

    city = plan.get("destination")
    per_traveler = {traveler_id: 0 for traveler_id in _plan_travelers(plan, data)}
    by_category = dict.fromkeys(
        ["transport", "lodging", "activities", "documents", "local_transport"], 0
    )
    problems = []

    def find(items, item_id):
        """Get an item, or write down why it cannot be priced."""
        item = items.get(item_id)
        if item is None:
            problems.append(f"unknown ID {item_id}")
        elif item["city"] != city:
            problems.append(f"{item_id} is not in destination {city}")
            return None
        return item

    def charge(category, traveler_ids, price):
        """Add the same price for each traveler in the list."""
        for traveler_id in traveler_ids:
            if traveler_id not in per_traveler:
                problems.append(f"traveler {traveler_id} is not in this trip")
                continue
            per_traveler[traveler_id] += price
            by_category[category] += price

    for ticket in plan.get("transport") or []:
        item = find(transport, ticket.get("transport_id"))
        if item:
            charge("transport", ticket.get("traveler_ids") or [], item["price_pp"])

    for stay in plan.get("lodging") or []:
        hotel = find(hotels, stay.get("hotel_id"))
        if not hotel:
            continue
        check_in, check_out = _to_date(stay.get("check_in")), _to_date(stay.get("check_out"))
        if not check_in or not check_out or check_out <= check_in:
            problems.append(f"bad check_in/check_out dates in {hotel['id']}")
            continue
        for room in stay.get("rooms") or []:
            night_price = hotel["room_price_per_night"].get(room.get("room_type"))
            guests = room.get("traveler_ids") or []
            if night_price is None:
                problems.append(f"{hotel['id']} has no room type {room.get('room_type')}")
            elif not guests:
                problems.append(f"a room in {hotel['id']} has no travelers")
            else:
                # The price is for the whole room, so the guests share it equally
                room_price = night_price * (check_out - check_in).days
                charge("lodging", guests, room_price / len(guests))

    for day in plan.get("days") or []:
        for item in day.get("items") or []:
            activity = find(activities, item.get("activity_id"))
            if activity:
                charge("activities", item.get("traveler_ids") or [], activity["price_pp"])

    # A set of pairs, so a document listed twice for a traveler is paid only once
    needed_docs = {
        (entry.get("doc_id"), traveler_id)
        for entry in plan.get("documents") or []
        for traveler_id in entry.get("traveler_ids") or []
    }
    for doc_id, traveler_id in needed_docs:
        document = rules["documents"].get(doc_id)
        if document:
            charge("documents", [traveler_id], document["fee_pp_ils"])
        else:
            problems.append(f"unknown document {doc_id}")

    if city in rules["destinations"]:
        trip = data["scenario"]["trip"]
        # + 1 because both the first and the last day are counted
        trip_days = (_to_date(trip["end_date"]) - _to_date(trip["start_date"])).days + 1
        daily_price = rules["destinations"][city]["local_transport_pp_per_day"]
        charge("local_transport", list(per_traveler), daily_price * trip_days)
    else:
        problems.append(f"unknown destination {city}")

    # Round only at the end, so small rounding errors do not add up
    return _result(
        problems,
        total=round(sum(by_category.values()), 2),
        by_category={name: round(cost, 2) for name, cost in by_category.items()},
        per_traveler={name: round(cost, 2) for name, cost in per_traveler.items()},
    )


def budget_ok(plan: dict, data: dict, relaxes: list | None = None) -> dict:
    """Check the plan's cost against the group budget and the personal budgets.

    The cost always comes from plan_cost. If the plan already has budget.total,
    this also checks that the number written there is correct.

    Input: plan, data (the budgets come from the scenario).
        relaxes (optional) = alternative["relaxes"]. If it has "budget", the
        limits are skipped. Use it only when checking an alternative.
    Output: ok, reason, total, by_category, per_traveler.

    Example: budget_ok(plan, data)
        -> {"ok": False, "reason": "group cost 21000 is over the budget 20000 by 1000",
            "total": 21000, "by_category": {...}, "per_traveler": {...}}
    """
    scenario = data["scenario"]
    cost = plan_cost(plan, data)
    total, per_traveler = cost["total"], cost["per_traveler"]

    problems = []
    if not cost["ok"]:
        # Some items have no price, so the real total can be higher
        problems.append(f"cannot price the whole plan: {cost['reason']}")

    if "budget" not in (relaxes or []):
        limit = scenario["group_budget_ils"]
        if total > limit:
            problems.append(
                f"group cost {total} is over the budget {limit} by {round(total - limit, 2)}"
            )
        for traveler in scenario["travelers"]:
            limit = traveler["personal_budget_ils"]  # None means no personal limit
            # A traveler who is not in the plan pays nothing
            share = per_traveler.get(traveler["id"], 0)
            if limit is not None and share > limit:
                problems.append(
                    f"{traveler['id']} pays {share}, over the personal budget {limit} "
                    f"by {round(share - limit, 2)}"
                )

    written_total = (plan.get("budget") or {}).get("total")
    # A difference of up to 1 is fine, because of rounding (same as the validator)
    if written_total is not None and abs(written_total - total) > 1:
        problems.append(f"budget.total says {written_total}, the real cost is {total}")

    return _result(
        problems, total=total, by_category=cost["by_category"], per_traveler=per_traveler
    )


def everyone_ok(plan: dict, data: dict, relaxes: list | None = None) -> dict:
    """Check that all the travelers of the scenario are in the plan.

    It looks only at plan["traveler_ids"]. If that list is missing, the plan is
    for everyone. Beds are checked in beds_ok.

    Input: plan, data.
        relaxes (optional) = alternative["relaxes"]. If it has "everyone_travels",
        leaving someone out is allowed. Use it only when checking an alternative.
    Output: ok, reason, missing_travelers (always listed, also when allowed).

    Example: everyone_ok(plan, data)
        -> {"ok": False, "reason": "<traveler_id> is not in the plan",
            "missing_travelers": ["<traveler_id>"]}
    """
    everyone = [traveler["id"] for traveler in data["scenario"]["travelers"]]
    going = _plan_travelers(plan, data)
    missing = [traveler_id for traveler_id in everyone if traveler_id not in going]

    problems = [f"unknown traveler {t}" for t in going if t not in everyone]
    if "everyone_travels" not in (relaxes or []):
        problems += [f"{traveler_id} is not in the plan" for traveler_id in missing]
    return _result(problems, missing_travelers=missing)


def doc_needed(
    traveler: dict, destination: str, dates: dict, data: dict, documents: list | None = None
) -> dict:
    """Check the passport and the entry documents of one traveler.

    Input: traveler, destination code, dates = {"start_date", "end_date"}
        (scenario["trip"] works), data.
        documents (optional) = plan["documents"], what the plan already includes.
        Without it, every document the destination needs is reported as missing.
    Output: ok, reason, passport_ok, missing_documents (list of doc IDs).
        passport_ok False: this traveler cannot enter the destination.
        Only missing_documents: the trip is possible, add them to the plan.

    Example: doc_needed(traveler, destination, scenario["trip"], data)
        -> {"ok": False, "reason": "<traveler_id> is missing document <doc_id>",
            "passport_ok": True, "missing_documents": ["<doc_id>"]}
    """
    info = data["rules.json"]["destinations"].get(destination)
    if info is None:
        return _result(
            [f"unknown destination {destination}"], passport_ok=False, missing_documents=[]
        )

    problems = []
    passport_rule = info["passport"]  # None means no passport is needed
    if passport_rule:
        # Some places want extra months after the trip. If there is no such field,
        # the passport must be valid only until the last day of the trip.
        extra_months = passport_rule.get("min_validity_months_after_departure", 0)
        valid_until = _add_months(_to_date(dates["end_date"]), extra_months)
        expires = _to_date(traveler.get("passport_expires"))
        if expires is None or expires < valid_until:
            problems.append(
                f"passport of {traveler['id']} expires {expires}, "
                f"but {destination} needs it valid until {valid_until}"
            )
    passport_ok = not problems

    already_have = {
        entry.get("doc_id")
        for entry in documents or []
        if traveler["id"] in (entry.get("traveler_ids") or [])
    }
    missing = [doc_id for doc_id in info["documents"] if doc_id not in already_have]
    problems += [f"{traveler['id']} is missing document {doc_id}" for doc_id in missing]

    return _result(problems, passport_ok=passport_ok, missing_documents=missing)


def is_open(activity: dict, date: str, start: str, end: str, data: dict) -> dict:
    """Check that an activity is open for the whole planned time.

    Checks: closed weekdays (for example Shabbat), special hours on some days,
    and that the planned time is not shorter than the activity's duration_min.

    Input: activity, date "YYYY-MM-DD", start and end "HH:MM", data.
    Output: ok, reason.

    Example: is_open(activity, "2027-03-13", "10:00", "12:00", data)
        -> {"ok": False, "reason": "<activity_id> is closed on sat (2027-03-13)"}
    """
    day, start_min, end_min = _to_date(date), _to_minutes(start), _to_minutes(end)
    if day is None or start_min is None or end_min is None:
        return _result([f"bad date or time: {date} {start}-{end}"])

    hours = _hours_on(activity, day)
    weekday = WEEKDAYS[day.weekday()]
    if hours is None:
        return _result([f"{activity['id']} is closed on {weekday} ({date})"])

    problems = []
    opens, closes = hours
    if start_min < _to_minutes(opens) or end_min > _to_minutes(closes):
        problems.append(
            f"{activity['id']} is open {opens}-{closes} on {weekday}, planned {start}-{end}"
        )
    if end_min - start_min < activity["duration_min"]:
        problems.append(f"{activity['id']} needs at least {activity['duration_min']} minutes")
    return _result(problems)


def steps_ok(activity: dict, traveler: dict, data: dict) -> dict:
    """Check that a place does not have too many steps for a traveler.

    Input: activity (a hotel dict works too, it also has "steps"), traveler, data.
    Output: ok, reason. A traveler with max_steps = None has no limit.

    Example: steps_ok(activity, traveler, data)
        -> {"ok": False, "reason": "<activity_id> has 14 steps, <traveler_id> can do 10"}
    """
    limit = traveler.get("max_steps")
    # "is not None", because a limit of 0 is a real limit
    if limit is not None and activity["steps"] > limit:
        return _result(
            [f"{activity['id']} has {activity['steps']} steps, {traveler['id']} can do {limit}"]
        )
    return _result([])


def diet_ok(activity: dict, traveler: dict, data: dict) -> dict:
    """Check that a food activity fits the traveler's diet.

    Input: activity, traveler, data.
    Output: ok, reason. Always ok if it is not food or the traveler has no diet.

    Example: diet_ok(activity, traveler, data)
        -> {"ok": False, "reason": "<activity_id> does not fit the vegetarian diet of ..."}
    """
    diet = traveler.get("dietary")
    if not diet or activity["category"] != "food":
        return _result([])
    # The field name is built from the diet: "vegetarian" -> "vegetarian_ok".
    # If the data has no such field, we cannot be sure, so the answer is not ok.
    if not activity.get(f"{diet}_ok"):
        return _result([f"{activity['id']} does not fit the {diet} diet of {traveler['id']}"])
    return _result([])


def overlaps(plan: dict) -> dict:
    """Find travelers who are in two activities at the same time.

    Input: plan. It checks only the activities in plan["days"], not flights or
        buses, because their hours are in the data and not in the plan.
    Output: ok (True = no overlaps), reason, conflicts (list of dicts).

    Example: overlaps(plan)
        -> {"ok": False, "reason": "...", "conflicts": [{"traveler_id": "...",
            "date": "2027-03-14", "activity_ids": ["...", "..."]}]}
    """
    problems, conflicts = [], []
    schedule = {}  # (traveler, date) -> the activities we already saw

    for day in plan.get("days") or []:
        for item in day.get("items") or []:
            activity_id = item.get("activity_id")
            start, end = _to_minutes(item.get("start")), _to_minutes(item.get("end"))
            if start is None or end is None:
                problems.append(f"bad time in {activity_id} on {day.get('date')}")
                continue
            for traveler_id in item.get("traveler_ids") or []:
                seen = schedule.setdefault((traveler_id, day.get("date")), [])
                for other_start, other_end, other_id in seen:
                    # "<" and not "<=": ending at 12:00 and starting at 12:00 is fine
                    if start < other_end and other_start < end:
                        problems.append(
                            f"{traveler_id} is in {other_id} and {activity_id} "
                            f"at the same time on {day.get('date')}"
                        )
                        conflicts.append(
                            {
                                "traveler_id": traveler_id,
                                "date": day.get("date"),
                                "activity_ids": [other_id, activity_id],
                            }
                        )
                seen.append((start, end, activity_id))
    return _result(problems, conflicts=conflicts)


def beds_ok(plan: dict, data: dict) -> dict:
    """Check that each traveler has exactly one bed every night of the trip.

    Also checks that no room has more people than its type allows.

    Input: plan, data (the trip dates come from the scenario).
    Output: ok, reason.

    Example: beds_ok(plan, data)
        -> {"ok": False, "reason": "<traveler_id> has 0 beds on the night of 2027-03-14"}
    """
    capacity = data["rules.json"]["room_types"]
    trip = data["scenario"]["trip"]
    problems = []
    beds = {}  # (traveler, night) -> number of beds

    for stay in plan.get("lodging") or []:
        hotel_id = stay.get("hotel_id")
        check_in, check_out = _to_date(stay.get("check_in")), _to_date(stay.get("check_out"))
        if not check_in or not check_out or check_out <= check_in:
            problems.append(f"bad check_in/check_out dates in {hotel_id}")
            continue
        for room in stay.get("rooms") or []:
            room_type, guests = room.get("room_type"), room.get("traveler_ids") or []
            if room_type not in capacity:
                problems.append(f"unknown room type {room_type} in {hotel_id}")
                continue
            if len(guests) > capacity[room_type]:
                problems.append(
                    f"{room_type} room in {hotel_id} has {len(guests)} people, "
                    f"the maximum is {capacity[room_type]}"
                )
            for traveler_id in guests:
                for night in _nights(check_in, check_out):
                    beds[traveler_id, night] = beds.get((traveler_id, night), 0) + 1

    for traveler_id in _plan_travelers(plan, data):
        for night in _nights(_to_date(trip["start_date"]), _to_date(trip["end_date"])):
            count = beds.get((traveler_id, night), 0)
            if count != 1:
                problems.append(f"{traveler_id} has {count} beds on the night of {night}")
    return _result(problems)


def transport_ok(plan: dict, data: dict) -> dict:
    """Check that each traveler has one ticket there and one ticket back.

    Also checks that each ticket belongs to the plan's destination, is on the
    right date (first trip day to go, last trip day to return), and that the
    flight or bus runs on that weekday (for example not on Shabbat).

    Input: plan, data (the trip dates come from the scenario).
    Output: ok, reason.

    Example: transport_ok(plan, data)
        -> {"ok": False, "reason": "<traveler_id> has 0 return tickets, needs exactly 1"}
    """
    transport = _by_id(data["transport.json"])
    trip = data["scenario"]["trip"]
    right_date = {"outbound": trip["start_date"], "return": trip["end_date"]}
    problems = []
    tickets = {}  # (traveler, direction) -> number of tickets

    for ticket in plan.get("transport") or []:
        item = transport.get(ticket.get("transport_id"))
        if item is None:
            problems.append(f"unknown transport {ticket.get('transport_id')}")
            continue
        if item["city"] != plan.get("destination"):
            problems.append(f"{item['id']} is not for destination {plan.get('destination')}")
            continue

        direction, day = item["direction"], _to_date(ticket.get("date"))
        if day is None:
            problems.append(f"bad date in {item['id']}: {ticket.get('date')}")
        else:
            if day != _to_date(right_date[direction]):
                problems.append(f"{item['id']} is on {day}, must be on {right_date[direction]}")
            weekday = WEEKDAYS[day.weekday()]
            if weekday not in item["days"]:
                problems.append(f"{item['id']} does not run on {weekday} ({day})")

        for traveler_id in ticket.get("traveler_ids") or []:
            key = (traveler_id, direction)
            tickets[key] = tickets.get(key, 0) + 1

    for traveler_id in _plan_travelers(plan, data):
        for direction in right_date:
            count = tickets.get((traveler_id, direction), 0)
            if count != 1:
                problems.append(f"{traveler_id} has {count} {direction} tickets, needs exactly 1")
    return _result(problems)


def timing_ok(plan: dict, data: dict) -> dict:
    """Check that activities fit the arrival and departure times.

    After arriving, a traveler needs transfer_min to reach the city.
    Before leaving, they need transfer_min plus a waiting time (buffer) at the
    airport or station. All these numbers come from rules.json.

    Input: plan, data.
    Output: ok, reason. A traveler without a ticket is skipped here, because
        transport_ok reports missing tickets.

    Example: timing_ok(plan, data)
        -> {"ok": False, "reason": "<activity_id> starts 2027-03-14 09:00, but
            <traveler_id> is ready only at 2027-03-14 13:30"}
    """
    rules = data["rules.json"]
    transport = _by_id(data["transport.json"])
    info = rules["destinations"].get(plan.get("destination"))
    if info is None:
        return _result([f"unknown destination {plan.get('destination')}"])

    problems = []
    # traveler -> (date, minutes). Python compares the date first, then the minutes,
    # so an activity on a day before the arrival is also found.
    ready_at, leave_at = {}, {}

    for ticket in plan.get("transport") or []:
        item, day = transport.get(ticket.get("transport_id")), _to_date(ticket.get("date"))
        if item is None or day is None:
            problems.append(f"cannot check the times of transport {ticket.get('transport_id')}")
            continue
        if item["direction"] == "outbound":
            moment = (day, _to_minutes(item["arrive"]) + info["transfer_min"])
            ready_at.update(dict.fromkeys(ticket.get("traveler_ids") or [], moment))
            continue

        # The buffer depends on the transport mode: the rule names start with it,
        # for example flight_checkin_buffer_min and bus_buffer_min
        buffer = next(
            (
                minutes
                for name, minutes in rules["timing"].items()
                if name.startswith(item["mode"]) and name.endswith("buffer_min")
            ),
            None,
        )
        if buffer is None:
            problems.append(f"no buffer rule for transport mode {item['mode']}")
            continue
        minutes = _to_minutes(item["depart"]) - buffer - info["transfer_min"]
        # For a very early departure the result can be below 0, so stop at midnight
        moment = (day, max(minutes, 0))
        leave_at.update(dict.fromkeys(ticket.get("traveler_ids") or [], moment))

    for plan_day in plan.get("days") or []:
        day = _to_date(plan_day.get("date"))
        for item in plan_day.get("items") or []:
            activity_id = item.get("activity_id")
            start, end = _to_minutes(item.get("start")), _to_minutes(item.get("end"))
            if day is None or start is None or end is None:
                problems.append(f"bad date or time in {activity_id} on {plan_day.get('date')}")
                continue
            for traveler_id in item.get("traveler_ids") or []:
                ready, leave = ready_at.get(traveler_id), leave_at.get(traveler_id)
                if ready and (day, start) < ready:
                    problems.append(
                        f"{activity_id} starts {day} {item['start']}, but {traveler_id} "
                        f"is ready only at {ready[0]} {_to_clock(ready[1])}"
                    )
                if leave and (day, end) > leave:
                    problems.append(
                        f"{activity_id} ends {day} {item['end']}, but {traveler_id} "
                        f"must leave by {leave[0]} {_to_clock(leave[1])}"
                    )
    return _result(problems)


def city_time(item: dict, data: dict) -> dict:
    """Say when a flight or bus lets travelers start, or when it makes them stop.

    It uses the same rules as timing_ok (transfer_min and the buffer), so a plan
    that respects these times passes timing_ok.

    Input: item = one full dict from transport.json, data.
    Output: ok, reason, ready_at, leave_by ("HH:MM"). Only one of the two has a value:
        ready_at for an outbound item: the travelers are in the city from this time.
        leave_by for a return item: activities must end by this time.

    Example: city_time(item, data)
        -> {"ok": True, "reason": "OK", "ready_at": "13:30", "leave_by": None}
    """
    rules = data["rules.json"]
    transfer = rules["destinations"][item["city"]]["transfer_min"]
    if item["direction"] == "outbound":
        ready_at = _to_clock(_to_minutes(item["arrive"]) + transfer)
        return _result([], ready_at=ready_at, leave_by=None)

    # The rule names start with the transport mode, see timing_ok
    for name, buffer in rules["timing"].items():
        if name.startswith(item["mode"]) and name.endswith("buffer_min"):
            minutes = _to_minutes(item["depart"]) - buffer - transfer
            return _result([], ready_at=None, leave_by=_to_clock(max(minutes, 0)))
    return _result(
        [f"no buffer rule for transport mode {item['mode']}"], ready_at=None, leave_by=None
    )


def destination_ok(
    destination: str, scenario: dict, data: dict, relaxes: list | None = None
) -> dict:
    """Check that the scenario allows this destination.

    Checks: it exists in rules.json, it is in destinations_allowed, and it is
    abroad if the scenario says abroad_only.
    It does not check passports. Use doc_needed for that.

    Input: destination code, scenario, data.
        relaxes (optional) = alternative["relaxes"]. If it has "abroad_only",
        that rule is skipped. Use it only when building an alternative.
    Output: ok, reason.

    Example: destination_ok(destination, scenario, data)
        -> {"ok": False, "reason": "<destination> is not abroad, but the scenario requires it"}
    """
    info = data["rules.json"]["destinations"].get(destination)
    if info is None:
        return _result([f"unknown destination {destination}"])

    problems = []
    if destination not in scenario["destinations_allowed"]:
        problems.append(f"{destination} is not in destinations_allowed")
    abroad_required = scenario.get("abroad_only") and "abroad_only" not in (relaxes or [])
    if abroad_required and not info["abroad"]:
        problems.append(f"{destination} is not abroad, but the scenario requires it")
    return _result(problems)


def candidates(
    destination: str, scenario: dict, data: dict, relaxes: list | None = None
) -> dict:
    """List the options that exist for one destination on the trip dates.

    It filters by destination_ok, city and dates only. Steps, diet, passport and
    budget are checked by the other functions.

    Input: destination code, scenario, data.
        relaxes (optional) = alternative["relaxes"], see destination_ok.
    Output: ok, reason, and 4 lists:
        outbound: transport that runs on the first day
        return: transport that runs on the last day
        hotels: all hotels in the city
        activities: activities open on at least one trip day. Each one gets an
            extra field open_on = {date: [open, close]} with the real hours.
        ok is False if the destination is not allowed, or if a list is empty.

    Example: candidates(destination, scenario, data)["hotels"] -> [{"id": "...", ...}]
    """
    lists = {"outbound": [], "return": [], "hotels": [], "activities": []}
    allowed = destination_ok(destination, scenario, data, relaxes)
    if not allowed["ok"]:
        return {**allowed, **lists}  # the reason, with empty lists

    first = _to_date(scenario["trip"]["start_date"])
    last = _to_date(scenario["trip"]["end_date"])
    travel_day = {"outbound": first, "return": last}

    for item in data["transport.json"]:
        weekday = WEEKDAYS[travel_day[item["direction"]].weekday()]
        if item["city"] == destination and weekday in item["days"]:
            lists[item["direction"]].append(item)

    lists["hotels"] = [h for h in data["hotels.json"] if h["city"] == destination]

    # _nights() skips the last date, but on the last day activities are possible
    trip_dates = _nights(first, last) + [last]
    for activity in data["activities.json"]:
        if activity["city"] != destination:
            continue
        hours_by_date = {day.isoformat(): _hours_on(activity, day) for day in trip_dates}
        open_on = {day: list(hours) for day, hours in hours_by_date.items() if hours}
        if open_on:
            # Make a new dict, so the original data does not change
            lists["activities"].append({**activity, "open_on": open_on})

    return _result([f"no {name} options" for name, items in lists.items() if not items], **lists)


def ids_exist(plan: dict, data: dict) -> dict:
    """Check that every ID in the plan is real, to catch things the AI made up.

    Checks destination, transport, hotels, activities, documents and travelers.
    If the plan has alternatives, their IDs are checked too.

    Input: plan, data.
    Output: ok, reason, unknown_ids (list).

    Example: ids_exist(plan, data)
        -> {"ok": False, "reason": "unknown hotel <id>", "unknown_ids": ["<id>"]}
    """
    rules = data["rules.json"]
    real = {
        "destination": set(rules["destinations"]),
        "document": set(rules["documents"]),
        "transport": set(_by_id(data["transport.json"])),
        "hotel": set(_by_id(data["hotels.json"])),
        "activity": set(_by_id(data["activities.json"])),
        "traveler": set(_by_id(data["scenario"]["travelers"])),
    }

    used = []  # (kind, id) pairs from the plan
    # An infeasible plan keeps its real content inside "alternatives"
    for part in [plan, *(plan.get("alternatives") or [])]:
        # An infeasible plan has no destination, so check it only if it is there
        if part.get("destination") is not None:
            used.append(("destination", part["destination"]))

        activity_items = [
            item for day in part.get("days") or [] for item in day.get("items") or []
        ]
        rooms = [room for stay in part.get("lodging") or [] for room in stay.get("rooms") or []]
        tickets = part.get("transport") or []
        documents = part.get("documents") or []

        used += [("transport", ticket.get("transport_id")) for ticket in tickets]
        used += [("hotel", stay.get("hotel_id")) for stay in part.get("lodging") or []]
        used += [("activity", item.get("activity_id")) for item in activity_items]
        used += [("document", entry.get("doc_id")) for entry in documents]

        # The plan itself is in this list because it can have its own traveler_ids
        for holder in [part, *tickets, *rooms, *activity_items, *documents]:
            used += [("traveler", t) for t in holder.get("traveler_ids") or []]
        # traveler_id is optional in a tradeoff
        used += [
            ("traveler", tradeoff["traveler_id"])
            for tradeoff in part.get("tradeoffs") or []
            if tradeoff.get("traveler_id")
        ]

    # dict.fromkeys removes duplicates and keeps the order
    unknown = [(kind, id_) for kind, id_ in dict.fromkeys(used) if id_ not in real[kind]]
    return _result(
        [f"unknown {kind} {id_}" for kind, id_ in unknown],
        unknown_ids=[id_ for _, id_ in unknown],
    )


def alternatives_complete(alternatives: list) -> dict:
    """Check that the alternatives of an infeasible plan are real plans.

    Each one needs a destination, and transport, lodging and days that are not
    empty. There must be at least MIN_ALTERNATIVES of them.
    It does not check that the content is correct. Use the other functions for that.

    Input: alternatives = plan["alternatives"].
    Output: ok, reason.

    Example: alternatives_complete([{"relaxes": ["budget"]}])
        -> {"ok": False, "reason": "need at least 2 alternatives, got 1; alternative 1 ..."}
    """
    alternatives = alternatives or []
    problems = []
    if len(alternatives) < MIN_ALTERNATIVES:
        problems.append(
            f"need at least {MIN_ALTERNATIVES} alternatives, got {len(alternatives)}"
        )
    for number, alternative in enumerate(alternatives, start=1):
        missing = [
            field
            for field in ("destination", "transport", "lodging", "days")
            if not (alternative or {}).get(field)
        ]
        if missing:
            problems.append(f"alternative {number} has no {', '.join(missing)}")
    return _result(problems)


# ---------- Demo ----------


def _demo(scenario_id: str) -> None:
    """Run every function on a small example built from the real data."""
    data = load_all(scenario_id)
    scenario = data["scenario"]
    trip, travelers = scenario["trip"], scenario["travelers"]
    everyone = [t["id"] for t in travelers]
    # The first destination that the scenario really allows
    destination = next(
        code
        for code in scenario["destinations_allowed"]
        if destination_ok(code, scenario, data)["ok"]
    )

    def show(title, result):
        # ensure_ascii=False keeps Hebrew readable
        print(f"\n{title}\n  {json.dumps(result, ensure_ascii=False)}")

    print(f"Scenario {scenario_id}, destination {destination}")

    for code in scenario["destinations_allowed"]:
        show(f"destination_ok, {code}", destination_ok(code, scenario, data))
        relaxed = destination_ok(code, scenario, data, relaxes=["abroad_only"])
        show(f"destination_ok, {code}, abroad_only relaxed", relaxed)

    options = candidates(destination, scenario, data)
    show(
        "candidates (only the IDs)",
        {
            key: [item["id"] for item in value] if isinstance(value, list) else value
            for key, value in options.items()
        },
    )

    # A small plan: first ticket each way, first hotel, a single room for everyone,
    # and one activity on a middle day, so it does not touch the travel times.
    # Dates like "2027-03-14" are in the right order also when compared as text.
    activity, date = next(
        (option, day)
        for option in options["activities"]
        for day in option["open_on"]
        if trip["start_date"] < day < trip["end_date"]
    )
    opens, closes = activity["open_on"][date]
    item = {
        "activity_id": activity["id"], "start": opens, "end": closes, "traveler_ids": everyone,
    }
    plan = {
        "scenario_id": scenario_id,
        "status": "feasible",
        "destination": destination,
        "transport": [
            {
                "transport_id": options[direction][0]["id"],
                "date": trip[date_field],
                "traveler_ids": everyone,
            }
            for direction, date_field in (("outbound", "start_date"), ("return", "end_date"))
        ],
        "lodging": [
            {
                "hotel_id": options["hotels"][0]["id"],
                "check_in": trip["start_date"],
                "check_out": trip["end_date"],
                "rooms": [{"room_type": "single", "traveler_ids": [t]} for t in everyone],
            }
        ],
        "days": [{"date": date, "items": [item]}],
        "documents": [],
    }

    show("plan_cost", plan_cost(plan, data))
    show("budget_ok", budget_ok(plan, data))
    # The same plan with a group budget of 1, so it must fail
    poor = {**data, "scenario": {**scenario, "group_budget_ils": 1}}
    show("budget_ok, budget too small", budget_ok(plan, poor))
    show("budget_ok, budget relaxed", budget_ok(plan, poor, relaxes=["budget"]))
    wrong_total = {**plan, "budget": {"total": 1}}
    show("budget_ok, wrong total in the plan", budget_ok(wrong_total, data))
    show("everyone_ok", everyone_ok(plan, data))
    without_first = {**plan, "traveler_ids": everyone[1:]}
    show("everyone_ok, one person left out", everyone_ok(without_first, data))
    allowed = everyone_ok(without_first, data, relaxes=["everyone_travels"])
    show("everyone_ok, everyone_travels relaxed", allowed)
    show("ids_exist", ids_exist(plan, data))
    show("ids_exist, made-up hotel", ids_exist({"lodging": [{"hotel_id": "FAKE"}]}, data))
    show("transport_ok", transport_ok(plan, data))
    one_way = {**plan, "transport": plan["transport"][:1]}
    show("transport_ok, no return ticket", transport_ok(one_way, data))
    show("timing_ok", timing_ok(plan, data))
    too_early = {**item, "start": "00:00"}
    first_day = {**plan, "days": [{"date": trip["start_date"], "items": [too_early]}]}
    show("timing_ok, activity before arrival", timing_ok(first_day, data))
    show("beds_ok", beds_ok(plan, data))
    show("beds_ok, no hotel", beds_ok({**plan, "lodging": []}, data))
    show("overlaps", overlaps(plan))
    twice = {**plan, "days": [{"date": date, "items": [item, item]}]}
    show("overlaps, same activity twice", overlaps(twice))
    show("is_open", is_open(activity, date, opens, closes, data))
    show("is_open, too late", is_open(activity, date, opens, "23:59", data))

    # The first Saturday on or after the start of the trip. It can be after the trip,
    # but is_open works for any date.
    start_day = _to_date(trip["start_date"])
    days_to_saturday = (WEEKDAYS.index("sat") - start_day.weekday()) % 7
    saturday = (start_day + timedelta(days=days_to_saturday)).isoformat()
    # One activity that is closed on Saturday and one that is open, if the data has them
    for is_closed in (True, False):
        place = next(
            (a for a in data["activities.json"] if ("sat" not in a["days"]) == is_closed), None
        )
        if place:
            result = is_open(place, saturday, place["open"], place["close"], data)
            show(f"is_open on Saturday, {place['id']}", result)

    # The traveler whose passport expires first is the most interesting one
    traveler = min(travelers, key=lambda t: t["passport_expires"])
    for code in scenario["destinations_allowed"]:
        show(f"doc_needed, {traveler['id']} to {code}", doc_needed(traveler, code, trip, data))

    # Travelers with a limit, or simply the first one if nobody has a limit
    limited = next((t for t in travelers if t["max_steps"] is not None), travelers[0])
    dieter = next((t for t in travelers if t["dietary"]), travelers[0])
    by_steps = sorted(options["activities"], key=lambda a: a["steps"])
    for place in (by_steps[0], by_steps[-1]):
        show(f"steps_ok, {limited['id']} in {place['id']}", steps_ok(place, limited, data))
    for place in [a for a in options["activities"] if a["category"] == "food"][:2]:
        show(f"diet_ok, {dieter['id']} in {place['id']}", diet_ok(place, dieter, data))

    show("alternatives_complete", alternatives_complete([plan, plan]))
    show("alternatives_complete, empty ones", alternatives_complete([{"relaxes": ["budget"]}]))


if __name__ == "__main__":
    # The Windows terminal may not use UTF-8 by default, and the data has Hebrew
    sys.stdout.reconfigure(encoding="utf-8")
    # Without an argument, use the first scenario file in the folder
    first_scenario = min(path.stem for path in SCENARIOS_DIR.glob("*.json"))
    _demo(sys.argv[1] if len(sys.argv) > 1 else first_scenario)
