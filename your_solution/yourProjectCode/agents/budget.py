"""The budget agent: checks what a plan costs, and suggests what to cut.

The verdict (OK or VETO) and every number come from tools.py, not from the AI.
The code finds every change that saves money, and the AI only chooses the best
ones from that list. If the AI skips a kind of change, the code adds one.

Run its test: python run_agent_test.py budget
"""

import copy
import json
from pathlib import Path

import llm
import tools
from data_loader import load_all

PROMPT_FILE = Path(__file__).resolve().parents[1] / "prompts" / "budget.md"

# The most suggestions we take from the AI. The code can add more, one for each
# kind of change that the AI skipped.
MAX_AI_SUGGESTIONS = 5

# The lists that tools.candidates returns
KINDS = ["outbound", "return", "hotels", "activities"]

# What the AI needs to know to choose. Steps and diet are not here, because the
# code already removed the changes that do not fit the travelers.
OPTION_FIELDS = ["id", "name", "category", "price_pp", "room_price_per_night", "quiet"]
TRAVELER_FIELDS = ["id", "personal_budget_ils", "wishes"]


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
        changes = _find_changes(plan, data, options)
        if changes:
            answers = []
            try:
                answers = _ask_ai(plan, data, cost, check["reason"], options, changes)
            except Exception as error:
                # The veto is already decided, so an AI problem must not hide it.
                # Only the error type is kept, because the message may have private details.
                trace.append(f"budget: the AI call failed ({type(error).__name__})")
            suggestions, notes = _choose(answers, changes)
            trace += [f"budget: {note}" for note in notes]
        trace.append(f"budget: {len(suggestions)} suggestions")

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


def _find_changes(plan: dict, data: dict, options: dict) -> dict:
    """Find every single change that is possible and saves money.

    A change replaces one ID with another of the same kind, or removes an activity.

    Output: {"Replace <old> with <new>": {"kind", "old", "saves_about"}, ...}
    """
    kind_of = {item["id"]: kind for kind in KINDS for item in options[kind]}
    total = tools.plan_cost(plan, data)["total"]

    users = {}  # ID in the plan -> the travelers who use it
    activity_ids = set()
    for use, key, people in _uses(plan):
        users.setdefault(use[key], set()).update(people)
        if key == "activity_id":
            activity_ids.add(use[key])

    changes = {}
    for old, people in users.items():
        possible = []  # (text, new ID or None, kind)
        if old in activity_ids:
            possible.append((f"Remove {old}", None, "activities"))
        kind = kind_of.get(old)  # None if it is not available on the trip dates
        for item in options[kind] if kind else []:
            if item["id"] != old and _can_use(item, kind, people, data):
                possible.append((f"Replace {old} with {item['id']}", item["id"], kind))

        for text, new, change_kind in possible:
            after = tools.plan_cost(_apply(plan, old, new), data)
            saving = round(total - after["total"], 2)
            if after["ok"] and saving > 0:
                changes[text] = {"kind": change_kind, "old": old, "saves_about": saving}
    return changes


def _ask_ai(
    plan: dict, data: dict, cost: dict, reason: str, options: dict, changes: dict
) -> list:
    """Ask the AI to choose from the changes. Its answer is not checked yet."""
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
        "changes": [
            {"change": text, "kind": info["kind"], "saves_about": info["saves_about"]}
            for text, info in changes.items()
        ],
    }
    # ensure_ascii=False keeps Hebrew readable
    answer = llm.ask(
        json.dumps(question, ensure_ascii=False),
        system=PROMPT_FILE.read_text(encoding="utf-8"),
        agent="budget",
    )
    suggestions = json.loads(llm.strip_fences(answer))["suggestions"]
    if not isinstance(suggestions, list):
        raise ValueError("suggestions is not a list")
    return suggestions


def _choose(answers: list, changes: dict) -> tuple:
    """Check the AI's choices, and add the kinds of change that it skipped.

    Only a text that is exactly in changes is accepted, and the saving is taken
    from there. So no ID, number or free text from the AI gets into the result.

    Output: (suggestions, biggest saving first; notes for the trace)
    """
    chosen, notes = [], []
    for answer in answers:
        text = answer.get("change") if isinstance(answer, dict) else None
        text = text.strip() if isinstance(text, str) else None
        if text not in changes:
            notes.append("dropped an AI suggestion: it is not in the list of valid changes")
        elif changes[text]["old"] in [changes[other]["old"] for other in chosen]:
            notes.append(f"dropped {text}: there is already a change for the same ID")
        elif len(chosen) == MAX_AI_SUGGESTIONS:
            notes.append(f"dropped {text}: more than {MAX_AI_SUGGESTIONS} suggestions")
        else:
            chosen.append(text)

    # This also works when the AI call failed, because then every kind was skipped
    for kind in KINDS:
        texts = [text for text, info in changes.items() if info["kind"] == kind]
        if texts and not any(text in chosen for text in texts):
            # The code looks only at money. It does not know the travelers' wishes.
            best = max(texts, key=lambda text: changes[text]["saves_about"])
            chosen.append(best)
            notes.append(f"the AI gave no valid change for {kind}, the code added: {best}")

    chosen.sort(key=lambda text: changes[text]["saves_about"], reverse=True)
    suggestions = [
        {"change": text, "saves_about": changes[text]["saves_about"]} for text in chosen
    ]
    return suggestions, notes


def _can_use(item: dict, kind: str, traveler_ids: set, data: dict) -> bool:
    """Check that these travelers can use a hotel or an activity (steps and diet).

    If not, the accessibility agent would veto it, and the number of rounds is limited.
    """
    for traveler in data["scenario"]["travelers"]:
        if traveler["id"] not in traveler_ids:
            continue
        # Transport has no steps, and only activities can be food
        if kind in ("hotels", "activities") and not tools.steps_ok(item, traveler, data)["ok"]:
            return False
        if kind == "activities" and not tools.diet_ok(item, traveler, data)["ok"]:
            return False
    return True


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
