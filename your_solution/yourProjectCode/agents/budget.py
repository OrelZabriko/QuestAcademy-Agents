"""The budget agent: checks what a plan costs, and suggests what to cut.

The verdict (OK or VETO) and every number come from tools.py, not from the AI.
The AI only picks which changes to suggest, and the code checks each one.

Run its test: python run_agent_test.py budget
"""

import copy
import json
import re
from pathlib import Path

import llm
import tools
from data_loader import load_all
from stage1_single_agent import strip_fences

PROMPT_FILE = Path(__file__).resolve().parents[1] / "prompts" / "budget.md"

# The only two kinds of change the AI may suggest (see prompts/budget.md)
REPLACE = re.compile(r"\s*replace\s+([\w-]+)\s+with\s+([\w-]+)", re.IGNORECASE)
REMOVE = re.compile(r"\s*remove\s+([\w-]+)", re.IGNORECASE)

# The lists that tools.candidates returns
KINDS = ["outbound", "return", "hotels", "activities"]

# What the AI needs to know about an option or a traveler. The rest is noise.
OPTION_FIELDS = [
    "id", "name", "category", "price_pp", "room_price_per_night", "steps", "vegetarian_ok",
]
TRAVELER_FIELDS = ["id", "personal_budget_ils", "max_steps", "dietary", "wishes"]


def budget(state: dict) -> dict:
    """Check the plan against the group budget and the personal budgets.

    Input: state with "scenario_id", "plan" (a trip_plan dict), and optional
        "relaxes" (alternative["relaxes"], only when checking an alternative).
    Output: verdict ("OK" or "VETO"), total, by_category, per_traveler, trace.
        A VETO also has reason and suggestions [{"change", "saves_about"}].
        Each saves_about is for that change alone, so do not add them together.
        suggestions can be empty, for example if nothing cheaper exists.

    Example: budget({"scenario_id": "<id>", "plan": plan})
        -> {"verdict": "VETO", "reason": "...", "total": 21305, ...,
            "trace": ["budget: VETO total 21305 > group 17000"]}
    """
    plan, relaxes = state["plan"], state.get("relaxes")
    data = load_all(state["scenario_id"])

    check = tools.budget_ok(plan, data, relaxes)
    cost = {key: check[key] for key in ("total", "by_category", "per_traveler")}
    if check["ok"]:
        return {"verdict": "OK", **cost, "trace": [f"budget: OK total {_money(cost['total'])}"]}

    over = _over_limits(cost, data["scenario"], relaxes)
    trace = [f"budget: VETO {problem}" for problem in over or [check["reason"]]]
    priced = tools.plan_cost(plan, data)
    if over and not priced["ok"]:
        trace.append(f"budget: the total is not complete: {priced['reason']}")

    suggestions = []
    # Cutting costs helps only if a limit is broken, not if budget.total is wrong.
    # And if part of the plan has no price, we cannot calculate what a change saves.
    if over and priced["ok"]:
        options = tools.candidates(plan["destination"], data["scenario"], data, relaxes)
        try:
            answers = _ask_ai(plan, data, cost, check["reason"], options)
        except Exception as error:
            # The veto is already decided, so an AI problem must not hide it.
            # Only the error type is kept, because the message may have private details.
            trace.append(f"budget: no suggestions, the AI call failed ({type(error).__name__})")
        else:
            suggestions, dropped = _check_suggestions(answers, plan, data, options)
            trace += [f"budget: dropped a suggestion: {why}" for why in dropped]
            trace.append(f"budget: {len(suggestions)} suggestions passed the checks")

    return {
        "verdict": "VETO",
        "reason": check["reason"],
        **cost,
        "suggestions": suggestions,
        "trace": trace,
    }


# ---------- Small internal helpers ----------


def _money(amount: float) -> str:
    """Write 21305.0 as "21305", but keep 21305.5 as it is."""
    return str(int(amount) if amount == int(amount) else amount)


def _over_limits(cost: dict, scenario: dict, relaxes: list | None) -> list:
    """List the broken limits as short texts, like "total 21305 > group 17000"."""
    if "budget" in (relaxes or []):
        return []
    over = []
    if cost["total"] > scenario["group_budget_ils"]:
        over.append(
            f"total {_money(cost['total'])} > group {_money(scenario['group_budget_ils'])}"
        )
    for traveler in scenario["travelers"]:
        limit = traveler["personal_budget_ils"]  # None means no personal limit
        share = cost["per_traveler"].get(traveler["id"], 0)
        if limit is not None and share > limit:
            over.append(f"{traveler['id']} {_money(share)} > personal {_money(limit)}")
    return over


def _ask_ai(plan: dict, data: dict, cost: dict, reason: str, options: dict) -> list:
    """Ask the AI what to cut. Return its raw suggestions, not checked yet."""
    scenario = data["scenario"]

    def pick(item, fields):
        return {field: item[field] for field in fields if field in item}

    question = {
        "problems": reason,
        "limits": {
            "group_budget_ils": scenario["group_budget_ils"],
            "travelers": [pick(t, TRAVELER_FIELDS) for t in scenario["travelers"]],
        },
        "cost": cost,
        "plan": {key: plan.get(key) for key in ("destination", "transport", "lodging", "days")},
        "candidates": {
            kind: [pick(item, OPTION_FIELDS) for item in options[kind]] for kind in KINDS
        },
    }
    # ensure_ascii=False keeps Hebrew readable
    answer = llm.ask(
        json.dumps(question, ensure_ascii=False),
        system=PROMPT_FILE.read_text(encoding="utf-8"),
    )
    suggestions = json.loads(strip_fences(answer))["suggestions"]
    if not isinstance(suggestions, list):
        raise ValueError("suggestions is not a list")
    return suggestions


def _check_suggestions(answers: list, plan: dict, data: dict, options: dict) -> tuple:
    """Keep only the suggestions that are real and really save money.

    The text and the saving are written again by the code, so no number or free
    text from the AI gets into the result.

    Output: (good suggestions, biggest saving first; reasons for the dropped ones)
    """
    good, dropped = {}, []  # good is {change: saving}, so duplicates disappear
    for answer in answers:
        text = answer.get("change") if isinstance(answer, dict) else None
        text = text if isinstance(text, str) else ""
        replace, remove = REPLACE.match(text), REMOVE.match(text)
        if replace:
            old, new = replace.groups()
            change = f"Replace {old} with {new}"
            problem = _replace_problem(old, new, plan, data, options)
        elif remove:
            old, new = remove.group(1), None
            change = f"Remove {old}"
            in_plan = any(key == "activity_id" and use[key] == old for use, key, _ in _uses(plan))
            problem = None if in_plan else f"{old} is not an activity in the plan"
        else:
            dropped.append("it is not in the form Replace or Remove")
            continue

        if problem:
            dropped.append(f"{change}: {problem}")
            continue
        before, after = tools.plan_cost(plan, data), tools.plan_cost(_apply(plan, old, new), data)
        saving = round(before["total"] - after["total"], 2)
        if not after["ok"]:
            dropped.append(f"{change}: {after['reason']}")
        elif saving <= 0:
            dropped.append(f"{change}: it does not save money")
        else:
            good[change] = saving

    by_saving = sorted(good.items(), key=lambda pair: pair[1], reverse=True)
    return [{"change": change, "saves_about": saving} for change, saving in by_saving], dropped


def _replace_problem(old: str, new: str, plan: dict, data: dict, options: dict) -> str | None:
    """Say why old cannot be replaced with new, or None if it can."""
    travelers = {t for use, key, people in _uses(plan) if use[key] == old for t in people}
    if not travelers:
        return f"{old} is not in the plan"

    # ID -> (which list it is in, the full item)
    known = {item["id"]: (kind, item) for kind in KINDS for item in options[kind]}
    if new not in known:
        return f"{new} is not one of the candidates"
    kind, item = known[new]
    if old not in known or known[old][0] != kind:
        return f"{old} and {new} are not the same kind"

    # Do not suggest a place that some travelers cannot use: the accessibility
    # agent would veto it, and the team has a limited number of rounds.
    for traveler in data["scenario"]["travelers"]:
        if traveler["id"] not in travelers:
            continue
        checks = []
        if kind in ("hotels", "activities"):
            checks.append(tools.steps_ok(item, traveler, data))
        if kind == "activities":
            checks.append(tools.diet_ok(item, traveler, data))
        for check in checks:
            if not check["ok"]:
                return check["reason"]
    return None


def _uses(plan: dict) -> list:
    """List every place in the plan that uses an ID we can change.

    Each one is (dict, name of the ID field in it, travelers who use it).
    """
    uses = [(t, "transport_id", t.get("traveler_ids") or []) for t in plan.get("transport") or []]
    for stay in plan.get("lodging") or []:
        guests = [t for room in stay.get("rooms") or [] for t in room.get("traveler_ids") or []]
        uses.append((stay, "hotel_id", guests))
    for day in plan.get("days") or []:
        for item in day.get("items") or []:
            uses.append((item, "activity_id", item.get("traveler_ids") or []))
    return uses


def _apply(plan: dict, old: str, new: str | None) -> dict:
    """Return a copy of the plan with old replaced by new everywhere.

    If new is None, the activity old is removed.
    """
    changed = copy.deepcopy(plan)  # the original plan must not change
    if new is None:
        for day in changed.get("days") or []:
            day["items"] = [i for i in day.get("items") or [] if i.get("activity_id") != old]
        return changed
    for use, key, _ in _uses(changed):
        if use[key] == old:
            use[key] = new
    return changed
