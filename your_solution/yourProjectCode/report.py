"""Turns the saved results of a scenario into a web page in Hebrew. No AI calls.

Usage: python report.py s2
       python report.py s1 s2 s3 s4

It reads trip_plan_<id>.json and trace_<id>.json from your_solution/outputs/, and
saves pages/trip_<id>.html. It never changes the results.

Where the text comes from:
- names, hours and prices: the data files
- costs and "why it fits": the checks in tools.py, which run again on the saved plan
- who said VETO: the trace

Safety: every text goes through esc(), so the browser shows it and never runs it.
The page has no JavaScript and loads nothing from the internet. This file does not
import llm.py, so it never reads the .env file.
"""

import argparse
import re
import sys
from datetime import date as Date
from html import escape
from pathlib import Path

import tools
from data_loader import SCENARIOS_DIR, load_all, read_json

CODE_DIR = Path(__file__).resolve().parent
OUTPUTS_DIR = CODE_DIR.parent / "outputs"
PAGES_DIR = CODE_DIR / "pages"
STYLE_FILE = CODE_DIR / "report.css"

# Tells the browser to block all scripts and all outside files, as a second lock
SECURITY_POLICY = "default-src 'none'; style-src 'unsafe-inline'"

MONTHS = [
    "ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
    "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר",
]
# Hebrew words for values in the data. A value that is not here is shown as it is.
WORDS = {
    "nature": "טבע", "culture": "תרבות", "food": "אוכל", "relax": "רוגע",
    "nightlife": "חיי לילה", "vegetarian": "צמחוני", "single": "חדר ליחיד",
    "double": "חדר זוגי", "flight": "טיסה", "bus": "אוטובוס",
}
AGENTS = {
    "travel_agent": "סוכן הנסיעות", "rules": "סוכן החוקים", "itinerary": "סוכן המסלול",
    "budget": "סוכן התקציב", "accessibility": "סוכן הנגישות",
}
ACTIONS = {
    "propose": "הצעה", "veto": "פסילה", "revise": "תיקון", "approve": "אישור",
    "escalate": "שאלה לאדם",
}
# How to find a wish in the data: the field and the value it must have.
# A wish that is not here is shown on the page as "not checked".
WISHES = {
    "טבע": ("category", "nature"),
    "חיי לילה": ("category", "nightlife"),
    "שקט": ("quiet", True),
}
# The English reasons from tools.py -> Hebrew. {0}, {1}... are the parts in brackets.
# A reason that is not here is shown in English, exactly as the agent wrote it.
REASONS = [
    (r"passport of (\S+) expires (\S+), but (\S+) needs it valid until (\S+)",
     "הדרכון של {0} בתוקף עד {1}, אבל ל{2} צריך דרכון בתוקף עד {3}"),
    (r"(\S+) is not abroad, but the scenario requires it", "{0} לא בחו\"ל, והדרישה היא טיול בחו\"ל"),
    (r"(\S+) is missing document (\S+)", "ל{0} חסר מסמך: {1}"),
    (r"group cost (\S+) is over the budget (\S+) by (\S+)",
     "המחיר לקבוצה הוא {0} ₪, והתקציב הוא {1} ₪. חריגה של {2} ₪"),
    (r"(\S+) pays (\S+), over the personal budget (\S+) by (\S+)",
     "החלק של {0} הוא {1} ₪, והתקציב האישי הוא {2} ₪. חריגה של {3} ₪"),
    (r"(\S+) is not in the plan", "{0} לא בתוכנית"),
    (r"(\S+) is closed on \S+ \((\S+)\)", "{0}: סגור ב-{1}"),
    (r"(\S+) is open (\S+)-(\S+) on \S+, planned (\S+)-(\S+)",
     "{0}: פתוח מ-{1} עד {2}, ובתוכנית מ-{3} עד {4}"),
    (r"(\S+) needs at least (\S+) minutes", "{0}: צריך לפחות {1} דקות"),
    (r"(\S+) has (\S+) steps, (\S+) can do (\S+)",
     "{0}: {1} מדרגות, והמגבלה של {2} היא {3}"),
    (r"(\S+) does not fit the (\S+) diet of (\S+)", "{0}: לא מתאים לתזונה של {2} ({1})"),
    (r"(\S+) is in (\S+) and (\S+) at the same time on (\S+)",
     "{0} נמצא בשני מקומות בו-זמנית ב-{3}: {1}, {2}"),
    (r"(\S+) has (\S+) beds on the night of (\S+)", "מספר המיטות של {0} בלילה של {2}: {1}"),
]


# ---------- Small helpers: they return plain text ----------


def money(amount) -> str:
    return f"{round(amount):,} ₪"


def short_date(text: str) -> str:
    """2027-03-11 -> 11.3.2027"""
    day = Date.fromisoformat(text)
    return f"{day.day}.{day.month}.{day.year}"


def date_range(first: str, last: str) -> str:
    start, end = Date.fromisoformat(first), Date.fromisoformat(last)
    if (start.year, start.month) == (end.year, end.month):
        return f"{start.day} עד {end.day} ב{MONTHS[end.month - 1]} {end.year}"
    return (f"{start.day} ב{MONTHS[start.month - 1]} עד "
            f"{end.day} ב{MONTHS[end.month - 1]} {end.year}")


def word(value) -> str:
    return WORDS.get(value, str(value))


def find_all(data: dict) -> dict:
    """Every item in the data by its ID: travelers, places, tickets, documents, cities."""
    lists = [data["scenario"]["travelers"], data["hotels.json"], data["activities.json"],
             data["transport.json"]]
    items = {item["id"]: item for items in lists for item in items}
    return {**items, **data["rules.json"]["documents"], **data["rules.json"]["destinations"]}


def in_hebrew(reason: str, items: dict) -> str:
    """Translate one reason from tools.py, and use names in place of IDs."""

    def readable(part: str) -> str:
        if part in items:
            return items[part]["name"]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", part):
            return short_date(part)
        if re.fullmatch(r"\d+(\.\d+)?", part):
            return f"{round(float(part)):,}"
        return word(part)

    for pattern, hebrew in REASONS:
        match = re.fullmatch(pattern, reason)
        if match:
            return hebrew.format(*[readable(part) for part in match.groups()])
    return reason


def names(ids: list, items: dict) -> str:
    return ", ".join(items[id_]["name"] for id_ in ids)


# ---------- Facts: checks that run on the saved plan ----------


def stays_of(traveler_id: str, plan: dict) -> list:
    """The hotel IDs where this traveler sleeps."""
    return [
        stay["hotel_id"] for stay in plan["lodging"]
        if any(traveler_id in room["traveler_ids"] for room in stay["rooms"])
    ]


def activities_of(traveler_id: str, plan: dict) -> list:
    """The activity IDs of this traveler, each one once."""
    ids = [item["activity_id"] for day in plan["days"] for item in day["items"]
           if traveler_id in item["traveler_ids"]]
    return list(dict.fromkeys(ids))


def check_plan(plan: dict, data: dict) -> list:
    """Run the checks of tools.py on one plan.

    Output: a list of (what was checked, [problems in Hebrew]). No problems = passed.
    """
    items, scenario = find_all(data), data["scenario"]
    going = [items[id_] for id_ in plan["traveler_ids"]]

    def problems(*results) -> list:
        found = [text for r in results if not r["ok"] for text in r["reason"].split("; ")]
        return list(dict.fromkeys(found))

    money_problems = problems(tools.budget_ok(plan, data))
    group = [p for p in money_problems if p.startswith("group cost")]
    personal = [p for p in money_problems if "over the personal budget" in p]
    hours = [
        tools.is_open(items[item["activity_id"]], day["date"], item["start"], item["end"], data)
        for day in plan["days"] for item in day["items"]
    ]
    steps = [
        tools.steps_ok(items[place], t, data) for t in going
        for place in stays_of(t["id"], plan) + activities_of(t["id"], plan)
    ]
    diet = [tools.diet_ok(items[a], t, data) for t in going for a in activities_of(t["id"], plan)]
    documents = [
        tools.doc_needed(t, plan["destination"], scenario["trip"], data, plan.get("documents"))
        for t in going
    ]
    rows = [
        ("תקציב הקבוצה", group),
        ("תקציב אישי", personal),
        ("המחיר חושב נכון", [p for p in money_problems if p not in group + personal]),
        ("היעד מותר" + (" (רק חו\"ל)" if scenario.get("abroad_only") else ""),
         problems(tools.destination_ok(plan["destination"], scenario, data))),
        ("כולם נוסעים", problems(tools.everyone_ok(plan, data))),
        ("דרכונים ומסמכים", problems(*documents)),
        ("שעות פתיחה", problems(*hours)),
        ("טיסות וזמני הגעה", problems(tools.transport_ok(plan, data), tools.timing_ok(plan, data))),
        ("מדרגות", problems(*steps)),
        ("אוכל", problems(*diet)),
        ("מיטה לכל אחד, בלי חפיפות", problems(tools.beds_ok(plan, data), tools.overlaps(plan))),
    ]
    return [(label, [in_hebrew(p, items) for p in found]) for label, found in rows]


def why_it_fits(traveler: dict, plan: dict, data: dict, cost: dict) -> list:
    """Facts about one traveler in one plan. Output: a list of (is it good, text)."""
    items, trip = find_all(data), data["scenario"]["trip"]
    id_, name, city = traveler["id"], traveler["name"], plan["destination"]
    hotels = [items[h] for h in stays_of(id_, plan)]
    mine = [items[a] for a in activities_of(id_, plan)]
    facts = []

    for wish in traveler.get("wishes") or []:
        if wish not in WISHES:
            facts.append((False, f"ביקשו \"{wish}\": הקוד לא יודע לבדוק את זה"))
            continue
        field, value = WISHES[wish]
        # A hotel has no category, so only a field like "quiet" is checked there
        found = [place["name"] for place in hotels + mine if place.get(field) == value]
        text = f"{wish}: {', '.join(found)}" if found else f"{wish}: אין בתוכנית הזאת"
        facts.append((bool(found), text))
        for hotel in hotels:
            if field in hotel and hotel[field] != value:
                facts.append((False, f"{wish}: המלון ({hotel['name']}) לא מסומן כך בנתונים"))

    limit = traveler.get("max_steps")
    if limit is not None:
        highest = max(hotels + mine, key=lambda place: place["steps"], default=None)
        if highest:
            facts.append((
                highest["steps"] <= limit,
                f"עד {limit} מדרגות: בתוכנית של {name} יש לכל היותר {highest['steps']} "
                f"({highest['name']})",
            ))
        group = {i["activity_id"] for day in plan["days"] for i in day["items"]}
        group |= {stay["hotel_id"] for stay in plan["lodging"]}
        too_high = [
            f"{place['name']} ({place['steps']} מדרגות)"
            for place in (items[p] for p in sorted(group))
            if place not in hotels + mine and not tools.steps_ok(place, traveler, data)["ok"]
        ]
        if too_high:
            facts.append((True, f"{name} לא במקומות האלה: {', '.join(too_high)}"))

    if traveler.get("dietary"):
        meals = [place for place in mine if place["category"] == "food"]
        bad = [m["name"] for m in meals if not tools.diet_ok(m, traveler, data)["ok"]]
        diet = word(traveler["dietary"])
        if bad:
            facts.append((False, f"{diet}: לא מתאים ב{', '.join(bad)}"))
        elif meals:
            facts.append((True, f"{diet}: מתאים ב{', '.join(m['name'] for m in meals)}"))
        else:
            facts.append((True, f"{diet}: אין מסעדות בתוכנית, אז אין מה לבדוק"))

    cap, share = traveler.get("personal_budget_ils"), cost["per_traveler"][id_]
    if cap is not None:
        facts.append((share <= cap, f"תקציב אישי: {money(share)} מתוך {money(cap)}"))

    document = tools.doc_needed(traveler, city, trip, data, plan.get("documents"))
    if not document["ok"]:
        facts += [(False, in_hebrew(p, items)) for p in document["reason"].split("; ")]
    elif items[city]["passport"]:
        expires = short_date(traveler["passport_expires"])
        facts.append((True, f"הדרכון בתוקף עד {expires}, וזה מספיק ל{items[city]['name']}"))
    else:
        facts.append((True, f"ל{items[city]['name']} לא צריך דרכון"))
    return facts


def find_organizer(data: dict) -> str | None:
    """The name of the traveler who organizes the trip, if the notes say who it is."""
    travelers = data["scenario"]["travelers"]
    return next((t["name"] for t in travelers if "מארגנ" in (t.get("notes") or "")), None)


def what_it_gives_up(plan: dict, data: dict) -> list:
    """Every rule that the plan breaks, and why somebody is left out, in Hebrew."""
    items = find_all(data)
    lost = [text for _, found in check_plan(plan, data) for text in found]
    for id_ in tools.everyone_ok(plan, data)["missing_travelers"]:
        lost += left_out_reasons(items[id_], plan, data)
    return lost


def left_out_reasons(traveler: dict, plan: dict, data: dict) -> list:
    """Why a traveler who is not in the plan cannot enter the destination, in Hebrew."""
    result = tools.doc_needed(traveler, plan["destination"], data["scenario"]["trip"], data)
    if result["passport_ok"]:
        return []
    return [in_hebrew(reason, find_all(data)) for reason in result["reason"].split("; ")]


# ---------- HTML: every text from the data goes through esc() ----------


def esc(text) -> str:
    """Make a text safe: < becomes &lt; and so on, so it can never become code."""
    return escape(str(text), quote=True)


def ltr(text) -> str:
    """A range of hours, which reads from left to right also in a Hebrew page."""
    return f'<bdi dir="ltr">{esc(text)}</bdi>'


def facts_html(facts: list) -> str:
    rows = "".join(
        f'<li class="{"good" if good else "warn"}">{esc(text)}</li>' for good, text in facts
    )
    return f'<ul class="facts">{rows}</ul>'


def budget_html(total: float, limit: float) -> str:
    """The price and a bar that shows how much of the budget it uses."""
    left = limit - total
    text = f"נשארו {money(left)}" if left >= 0 else f"{money(-left)} מעל התקציב"
    # The full width is the bigger number, so the budget line is always inside the bar
    full = max(total, limit)
    return (
        f'<div class="cost"><strong>{esc(money(total))}</strong>'
        f'<div class="bar"><i class="{"over" if left < 0 else ""}" '
        f'style="width:{total / full * 100:.1f}%"></i>'
        f'<b style="inset-inline-start:{limit / full * 100:.1f}%"></b></div>'
        f"<span>מתוך {esc(money(limit))}. {esc(text)}</span></div>"
    )


def days_html(plan: dict, data: dict) -> str:
    """One column for each day: tickets and activities, in order."""
    items, weekdays = find_all(data), data["rules.json"]["days"]
    going = plan["traveler_ids"]

    def who(ids: list) -> str:
        missing = [id_ for id_ in going if id_ not in ids]
        if not missing:
            return "כולם"
        if len(missing) == 1 and len(ids) > 1:
            return f"כולם חוץ מ{items[missing[0]]['name']}"
        return names(ids, items)

    def card(start, end, kind, name, price, ids) -> tuple:
        return start, (
            f'<li class="stop {esc(kind)}"><span class="time">{ltr(f"{start}–{end}")}</span>'
            f"<h4>{esc(name)}</h4><p>{esc(who(ids))}</p>"
            f'<p class="price">{esc(money(price) + " לאדם" if price else "חינם")}</p></li>'
        )

    dates = {day["date"] for day in plan["days"]} | {t["date"] for t in plan["transport"]}
    columns = []
    for date in sorted(dates):
        cards = []
        for ticket in plan["transport"]:
            if ticket["date"] == date:
                item = items[ticket["transport_id"]]
                cards.append(card(item["depart"], item["arrive"], "travel", item["name"],
                                  item["price_pp"], ticket["traveler_ids"]))
        for day in plan["days"]:
            for stop in day["items"] if day["date"] == date else []:
                item = items[stop["activity_id"]]
                cards.append(card(stop["start"], stop["end"], item["category"], item["name"],
                                  item["price_pp"], stop["traveler_ids"]))
        cards.sort(key=lambda pair: pair[0])
        day = Date.fromisoformat(date)
        weekday = weekdays[tools.WEEKDAYS[day.weekday()]]
        columns.append(
            f'<section class="day"><h3>{esc(weekday)} <small>{day.day}.{day.month}</small></h3>'
            f'<ul>{"".join(html for _, html in cards)}</ul></section>'
        )
    return f'<div class="days">{"".join(columns)}</div>'


def hotels_html(plan: dict, data: dict) -> str:
    items, rows = find_all(data), []
    for stay in plan["lodging"]:
        hotel = items[stay["hotel_id"]]
        nights = (Date.fromisoformat(stay["check_out"]) - Date.fromisoformat(stay["check_in"])).days
        for room in stay["rooms"]:
            price = hotel["room_price_per_night"][room["room_type"]] * nights
            rows.append(
                f"<tr><th>{esc(names(room['traveler_ids'], items))}</th>"
                f"<td>{esc(hotel['name'])}</td><td>{esc(word(room['room_type']))}</td>"
                f"<td>{esc(hotel['steps'])} מדרגות</td>"
                f"<td>{esc(money(price))} ל-{nights} לילות</td></tr>"
            )
    return f'<div class="scroll"><table class="hotels">{"".join(rows)}</table></div>'


def travelers_html(plan: dict, data: dict) -> str:
    """One card for each traveler, also for someone who is left out."""
    cost, cards = tools.plan_cost(plan, data), []
    for traveler in data["scenario"]["travelers"]:
        name = esc(traveler["name"])
        if traveler["id"] in plan["traveler_ids"]:
            price = esc(money(cost["per_traveler"][traveler["id"]]))
            facts = facts_html(why_it_fits(traveler, plan, data, cost))
            tradeoffs = "".join(
                f'<p class="tradeoff"><b>פשרה:</b> {esc(t["issue"])}. {esc(t["decision"])}. '
                f"{esc(t['reason'])}</p>"
                for t in plan.get("tradeoffs") or [] if t.get("traveler_id") == traveler["id"]
            )
            cards.append(f"<article><h3>{name} <small>{price}</small></h3>{facts}{tradeoffs}"
                         "</article>")
        else:
            facts = facts_html([(False, r) for r in left_out_reasons(traveler, plan, data)])
            cards.append(f'<article class="out"><h3>{name} <small>לא בטיול הזה</small></h3>'
                         f"{facts}</article>")
    # Tradeoffs for the whole group have no traveler
    shared = "".join(
        f'<p class="tradeoff"><b>פשרה לכל הקבוצה:</b> {esc(t["issue"])}. {esc(t["decision"])}. '
        f"{esc(t['reason'])}</p>"
        for t in plan.get("tradeoffs") or [] if not t.get("traveler_id")
    )
    return f'<div class="people">{"".join(cards)}</div>{shared}'


def checks_html(plan: dict, data: dict) -> str:
    facts = [
        (not found, label + (f": {'; '.join(found)}" if found else ""))
        for label, found in check_plan(plan, data)
    ]
    return f'<div class="checks">{facts_html(facts)}</div>'


def plan_html(plan: dict, data: dict) -> str:
    """Everything about one plan: days, hotels, travelers and checks."""
    return (
        f"<h2>יום אחרי יום</h2>{days_html(plan, data)}"
        f"<h2>איפה ישנים</h2>{hotels_html(plan, data)}"
        f"<h2>למה זה מתאים לכל אחד</h2>{travelers_html(plan, data)}"
        "<h2>מה נבדק</h2><p>הקוד בדק שוב את התוכנית השמורה כשהדף נוצר.</p>"
        f"{checks_html(plan, data)}"
    )


def compare_html(plan: dict, data: dict) -> str:
    """The alternatives side by side, and what each one gives up."""
    items, limit = find_all(data), data["scenario"]["group_budget_ils"]
    all_checks = [check_plan(option, data) for option in plan["alternatives"]]
    # What at least one alternative gives up. The other checks passed in all of them.
    differ = [label for label, found in sum(all_checks, []) if found]
    cards = []
    for option, checks in zip(plan["alternatives"], all_checks):
        gives_up = facts_html([(False, text) for text in what_it_gives_up(option, data)])
        keeps = ", ".join(label for label, found in checks if not found and label in differ)
        total = tools.plan_cost(option, data)["total"]
        cards.append(
            f"<article><h3>{esc(items[option['destination']]['name'])}</h3>"
            f"{budget_html(total, limit)}<h4>על מה מוותרים</h4>{gives_up}"
            f'<p class="keeps"><b>מה נשמר:</b> {esc(keeps)}, וכל שאר הבדיקות</p></article>'
        )
    return f'<div class="options">{"".join(cards)}</div>'


def veto_html(trace: list, data: dict) -> str:
    """Who said VETO and why. The same VETO in several rounds is one row."""
    items, vetoes = find_all(data), {}
    for event in trace:
        if event["action"] == "veto":
            rounds = vetoes.setdefault((event["agent"], event["summary"]), [])
            if event.get("round") not in rounds:
                rounds.append(event.get("round"))
    if not vetoes:
        rows = "<p>אף סוכן לא פסל.</p>"
    else:
        rows = ""
        for (agent, summary), rounds in vetoes.items():
            # "<title>: <reason>; <reason>", the title says what was rejected
            match = re.match(r"(.*?פסילה[^:]*): (.*)", summary, re.DOTALL)
            title, reasons = match.groups() if match else ("פסילה", summary)
            text = "".join(f"<p>{esc(in_hebrew(r, items))}</p>" for r in reasons.split("; "))
            label = "סבב" if len(rounds) == 1 else "סבבים"
            rows += (
                f"<li><b>{esc(AGENTS.get(agent, agent))}</b>"
                f"<div><h3>{esc(title)}</h3>{text}</div>"
                f"<small>{label} {esc(', '.join(map(str, rounds)))}</small></li>"
            )
        rows = f'<ol class="vetoes">{rows}</ol>'

    log = "".join(
        f"<tr><td>{esc(e['step'])}</td><td>{esc(AGENTS.get(e['agent'], e['agent']))}</td>"
        f"<td>{esc(ACTIONS.get(e['action'], e['action']))}</td>"
        f'<td dir="auto">{esc(e["summary"])}</td></tr>'
        for e in trace
    )
    return (
        f"{rows}<details><summary>יומן הריצה המלא ({len(trace)} צעדים, כמו שנשמר)</summary>"
        f'<div class="scroll"><table class="log">{log}</table></div></details>'
    )


def build_page(plan: dict, trace: list, data: dict, decision: dict | None = None) -> str:
    """Make the whole page.

    Input: a saved plan, its trace, and load_all().
        decision (optional) = what choose.py saves about the human's choice. Then
        plan is the chosen alternative.
    """
    known = tools.ids_exist(plan, data)
    if not known["ok"]:
        raise ValueError(f"cannot build the page: {known['reason']}")

    scenario, items = data["scenario"], find_all(data)
    everyone = [t["id"] for t in scenario["travelers"]]
    plan = {"traveler_ids": everyone, **plan}
    trip = scenario["trip"]
    dates = date_range(trip["start_date"], trip["end_date"])
    length = (Date.fromisoformat(trip["end_date"]) - Date.fromisoformat(trip["start_date"])).days + 1

    if decision:
        title = f"{length} ימים ב{items[plan['destination']]['name']}"
        side = budget_html(tools.plan_cost(plan, data)["total"], scenario["group_budget_ils"])
        who = decision["chosen_by"]
        heading = f"הבחירה של {who}" if who else "הבחירה"
        body = (
            f'<main><h2>{esc(heading)}: {esc(decision["name"])}</h2>'
            f"<p>{esc(decision['question'])}</p><h3>על מה מוותרים</h3>"
            f"{facts_html([(False, text) for text in decision['gives_up']])}"
            f"{plan_html(plan, data)}</main>"
        )
    elif plan["status"] == "feasible":
        title = f"{length} ימים ב{items[plan['destination']]['name']}"
        side = budget_html(tools.plan_cost(plan, data)["total"], scenario["group_budget_ils"])
        body = f"<main>{plan_html(plan, data)}</main>"
    else:
        options = [{"traveler_ids": everyone, **option} for option in plan["alternatives"]]
        plan = {**plan, "alternatives": options}
        title = "אין טיול שעומד בכל הדרישות"
        # The organizer is the one who has to answer, if the data says who it is
        organizer = find_organizer(data)
        to = f"השאלה ל{organizer}" if organizer else "השאלה למי שמארגן את הטיול"
        side = f'<div class="ask"><h2>{esc(to)}</h2><p>{esc(plan["question_for_human"])}</p></div>'
        reasons = "".join(f"<li>{esc(text)}</li>" for text in plan["violated_constraints"])
        full = "".join(
            f"<details><summary>התוכנית המלאה: {esc(items[o['destination']]['name'])}, "
            f"{esc(money(tools.plan_cost(o, data)['total']))}</summary>{plan_html(o, data)}</details>"
            for o in options
        )
        body = (
            f"<main><h2>{len(options)} חלופות, כל אחת מוותרת על משהו</h2>"
            f"{compare_html(plan, data)}{full}"
            f'<h2>למה אין תוכנית רגילה</h2><ul class="blocked">{reasons}</ul></main>'
        )

    return f"""<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{SECURITY_POLICY}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>
{STYLE_FILE.read_text(encoding="utf-8")}</style>
</head>
<body>
<header><div class="wrap">
<div><p>{esc(scenario["title"])}</p><h1>{esc(title)}</h1>
<p class="dates">{esc(dates)}, {len(plan["traveler_ids"])} מטיילים</p><p>{esc(scenario["story"])}</p></div>
{side}
</div></header>
{body}
<section class="team"><div><h2>מי אמר VETO, ולמה</h2>
{veto_html(trace, data)}
</div></section>
</body>
</html>
"""


def main() -> None:
    available = sorted(path.stem for path in SCENARIOS_DIR.glob("*.json"))
    parser = argparse.ArgumentParser(description="Make a web page from the saved results.")
    parser.add_argument("scenario_ids", nargs="+", choices=available, metavar="scenario_id",
                        help=f"one or more of: {', '.join(available)}")
    for scenario_id in dict.fromkeys(parser.parse_args().scenario_ids):
        plan_file = OUTPUTS_DIR / f"trip_plan_{scenario_id}.json"
        trace_file = OUTPUTS_DIR / f"trace_{scenario_id}.json"
        if not plan_file.exists() or not trace_file.exists():
            sys.exit(f"No saved result for {scenario_id}. Run first: python main.py {scenario_id}")
        page = build_page(read_json(plan_file), read_json(trace_file), load_all(scenario_id))
        PAGES_DIR.mkdir(exist_ok=True)
        path = PAGES_DIR / f"trip_{scenario_id}.html"
        path.write_text(page, encoding="utf-8")
        print(f"Saved {path}")


if __name__ == "__main__":
    # The Windows terminal may not use UTF-8 by default, and the data has Hebrew
    sys.stdout.reconfigure(encoding="utf-8")
    main()
