"""The travel agent: manages the team, in rounds, until the plan is approved.

It does not plan or check anything itself. It decides who works when, passes the
messages between the agents, counts the rounds and keeps the trace. The agents
never call each other.

The flow is a LangGraph graph. Each function that starts with "node_" is one step.
One "run" is up to MAX_ROUNDS rounds of these steps:

    itinerary -> rules -> budget -> accessibility -> decide
        ^                                              |
        +------------- a new round, after a VETO ------+

The whole flow:

    check_destinations -> the normal run -> approved: the end
    not approved -> find_alternatives -> next_alternative -> a run -> next_alternative ...
    no more alternatives -> escalate: ask the human to choose

Each alternative gives up exactly one rule, and goes through the same steps.

Run it: python main.py <scenario_id>
"""

import json
import re
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

import llm
import tools
from agents.accessibility import accessibility
from agents.budget import budget
from agents.itinerary import itinerary
from agents.rules import rules
from data_loader import load_all

PROMPT_FILE = Path(__file__).resolve().parent / "prompts" / "travel_agent.md"

MAX_ROUNDS = 3

# LangGraph stops a graph that takes too many steps. The rounds and the list of
# alternatives already limit this graph, so this number only has to be high enough.
MAX_STEPS = 1000

AGENTS = {
    "rules": rules,
    "itinerary": itinerary,
    "budget": budget,
    "accessibility": accessibility,
}
# The agents that check a plan, in the order they run
CHECKERS = ["rules", "budget", "accessibility"]

# Texts for the trace
HEBREW_NAMES = {
    "rules": "סוכן החוקים",
    "itinerary": "סוכן המסלול",
    "budget": "סוכן התקציב",
    "accessibility": "סוכן הנגישות",
}
APPROVED_TEXTS = {
    "rules": "התוכנית עומדת בכל החוקים",
    "budget": "התוכנית בתוך התקציב",
    "accessibility": "כל מטייל יכול להשתתף בכל מה ששובץ לו",
}

# The rules that an alternative can give up: what it is in Hebrew, and which agent
# checks this rule
RELAXES = {
    "budget": ("מגבלת התקציב", "budget"),
    "abroad_only": ("הדרישה לטיול בחו\"ל", "rules"),
    "everyone_travels": ("הדרישה שכולם נוסעים", "accessibility"),
    "passport": ("כלל הדרכון", "rules"),
}
# Tried only if the others did not give enough approved alternatives
LAST_RESORT = "passport"

# What a new run starts with
NEW_RUN = {
    "title": "",
    "relaxes": [],
    "traveler_ids": None,
    "round": 1,
    "plan": None,
    "feedback": [],
    "last_plan": None,
    "last_feedback": [],
    "status": "running",
}


class State(TypedDict):
    """What the graph remembers between the steps."""

    scenario_id: str
    trace: list

    # The current run: the normal one, or one alternative
    title: str  # which alternative it is, in Hebrew. Empty in the normal run.
    relaxes: list  # the rule that the alternative gives up. Empty in the normal run.
    traveler_ids: list | None  # who travels, None = everyone
    destinations: list  # the codes that the itinerary agent may choose from
    round: int
    plan: dict | None  # the plan of this round, None if there is no valid plan
    feedback: list  # what is wrong in this round, one entry for each VETO
    last_plan: dict | None  # the last plan that was checked, for the next round
    last_feedback: list  # the feedback on last_plan
    status: str  # "running", "approved" or "stopped"

    # What is kept for the end
    rules_answers: dict  # {given up rule, or "" for none: "destinations" from the rules agent}
    normal_plans: dict  # {destination: {"plan", "feedback"}}, the last plan of the normal run
    normal_feedback: list  # what was still wrong at the end of the normal run
    to_try: list  # alternatives that did not run yet: {"relax", "destinations", "traveler_ids"}
    tried: list  # alternatives that ran, see travel_agent()
    result: dict


def travel_agent(scenario_id: str) -> dict:
    """Plan one scenario with the whole team.

    Input: scenario_id.
    Output: status, plan, trace, feedback, tried, missing.
        status: "feasible" = the plan was approved.
            "infeasible" = no plan keeps all the rules, but there are enough
            approved alternatives, and the plan asks the human to choose.
            "failed" = not enough approved alternatives. plan is None.
        plan: a trip_plan dict, ready to save.
        trace: a list of {"step", "agent", "action", "summary", "round"}.
        feedback: what was still wrong at the end of the normal run, a list of
            {"agent", "reason", "problems", "suggestions"}. Empty if feasible.
            If the last round gave no valid plan, the first entry says why, and
            the others are the problems of the last plan, which are not fixed.
        tried: the alternatives, a list of
            {"relaxes", "destinations", "approved", "plan", "feedback"}.
        missing: only if failed, what is missing in the alternatives.

    Example: travel_agent("<scenario_id>")
        -> {"status": "feasible", "plan": {...}, "trace": [...], "feedback": [],
            "tried": [], "missing": None}
    """
    final = GRAPH.invoke(
        {
            **NEW_RUN,
            "scenario_id": scenario_id,
            "trace": [],
            "destinations": [],
            "rules_answers": {},
            "normal_plans": {},
            "normal_feedback": [],
            "to_try": [],
            "tried": [],
            "result": {},
        },
        {"recursion_limit": MAX_STEPS},
    )
    return {
        "status": final["result"]["status"],
        "plan": final["result"]["plan"],
        "trace": final["trace"],
        "feedback": final["normal_feedback"],
        "tried": final["tried"],
        "missing": final["result"].get("missing"),
    }


# ---------- Small internal helpers ----------


def _add_event(state: State, agent: str, action: str, summary: str) -> list:
    """Return the trace with one more event. The steps are 1, 2, 3...

    In an alternative, the summary starts with which alternative it is.
    """
    event = {
        "step": len(state["trace"]) + 1,
        "agent": agent,
        "action": action,
        "summary": f"{state['title']}: {summary}" if state["title"] else summary,
        "round": state["round"],
    }
    return [*state["trace"], event]


def _city(data: dict, code: str) -> str:
    """The Hebrew name of a destination."""
    return data["rules.json"]["destinations"][code]["name"]


def _cities(data: dict, codes) -> str:
    """The Hebrew names of some destinations, as "a, b"."""
    return ", ".join(_city(data, code) for code in codes)


def _staying_home(data: dict, traveler_ids: list | None) -> list:
    """The names of the travelers who are not in the list. None = everyone travels."""
    if traveler_ids is None:
        return []
    travelers = data["scenario"]["travelers"]
    return [t["name"] for t in travelers if t["id"] not in traveler_ids]


def _money(amount: float) -> str:
    """Write 21305.0 as "21,305"."""
    return f"{amount:,.0f}"


def _describe(state: State, plan: dict) -> str:
    """A plan in a few Hebrew words: where to, and how much it costs."""
    city = _city(load_all(state["scenario_id"]), plan["destination"])
    return f"{city}, עלות {_money(plan['budget']['total'])} ש\"ח"


def _feedback(agent: str, result: dict) -> dict:
    """The part of a VETO that goes back to the itinerary agent."""
    return {
        "agent": agent,
        "reason": result["reason"],
        # Not every agent returns both of these
        "problems": result.get("problems", []),
        "suggestions": result.get("suggestions", []),
    }


def _request(state: State, **more) -> dict:
    """What every agent gets in this run, and what only this agent gets."""
    request = {"scenario_id": state["scenario_id"], **more}
    if state["relaxes"]:
        request["relaxes"] = state["relaxes"]
    if state["traveler_ids"] is not None:
        request["traveler_ids"] = state["traveler_ids"]
    return request


def _allowed(destinations: dict) -> list:
    """The codes of the allowed destinations, from the answer of the rules agent."""
    return [code for code, info in destinations.items() if info["allowed"]]


def _print_result(agent: str, title: str, reason: str | None, lines: list) -> None:
    """Show on the screen what an agent said. Its own trace lines are only here."""
    print(f"  {agent}: {title}")
    for piece in reason.split("; ") if reason else []:
        print(f"    - {piece}")
    for line in lines:
        # The VETO lines only repeat the reasons
        if not line.startswith(f"{agent}: VETO"):
            print(f"      {line}")


# ---------- The steps of one run ----------


def node_check_destinations(state: State) -> dict:
    """Ask the rules agent where the group may go, before any planning."""
    print("\nBefore round 1: checking the destinations")
    data = load_all(state["scenario_id"])
    result = AGENTS["rules"](_request(state))
    _print_result("rules", result["verdict"], result.get("reason"), result["trace"])

    trace = _add_event(state, "travel_agent", "propose", "פותח משימה ומחלק עבודה לסוכנים")
    for code, info in result["destinations"].items():
        if not info["allowed"]:
            summary = f"פסילה של {_city(data, code)}: {info['reason']}"
            trace = _add_event({**state, "trace": trace}, "rules", "veto", summary)
    changes = {"rules_answers": {"": result["destinations"]}}

    allowed = _allowed(result["destinations"])
    if not allowed:
        feedback = [_feedback("rules", result)]
        return {**changes, "trace": trace, "status": "stopped", "normal_feedback": feedback}
    summary = f"יעדים מותרים: {_cities(data, allowed)}"
    trace = _add_event({**state, "trace": trace}, "rules", "approve", summary)
    return {**changes, "trace": trace, "destinations": allowed}


def node_itinerary(state: State) -> dict:
    """Ask the itinerary agent for a plan, or for a fix of the last plan."""
    print(f"\nRound {state['round']} of {MAX_ROUNDS}")
    request = _request(state, destinations=state["destinations"])
    if state["last_plan"]:
        request["previous_plan"] = state["last_plan"]
        request["feedback"] = state["last_feedback"]
    result = AGENTS["itinerary"](request)

    plan, error = result["plan"], result.get("error")
    if plan:
        summary = "תוכנית מתוקנת" if state["last_plan"] else "הצעה לטיול"
        summary += f": {_describe(state, plan)}"
        feedback = []
    else:
        summary = "לא הצלחתי לבנות תוכנית תקינה"
        feedback = [_feedback("itinerary", {"reason": error})]
    _print_result("itinerary", "plan ready" if plan else "NO PLAN", error, result["trace"])

    action = "propose" if state["round"] == 1 else "revise"
    return {
        "plan": plan,
        "feedback": feedback,
        "trace": _add_event(state, "itinerary", action, summary),
    }


def _checker_node(agent: str):
    """Make the step of one checking agent. The three steps differ only in the agent."""

    def node(state: State) -> dict:
        result = AGENTS[agent](_request(state, plan=state["plan"]))
        _print_result(agent, result["verdict"], result.get("reason"), result["trace"])
        if result["verdict"] == "OK":
            action, summary, feedback = "approve", APPROVED_TEXTS[agent], []
            if any(RELAXES[relax][1] == agent for relax in state["relaxes"]):
                # The normal text would be wrong here, because one rule was not checked
                summary = "אין בעיות, חוץ מהכלל שהחלופה מוותרת עליו"
        else:
            action, summary = "veto", f"פסילה: {result['reason']}"
            feedback = [_feedback(agent, result)]
        return {
            "feedback": state["feedback"] + feedback,
            "trace": _add_event(state, agent, action, summary),
        }

    return node


def node_decide(state: State) -> dict:
    """End of a round: approve the plan, start a new round, or stop this run."""
    round_, plan, feedback = state["round"], state["plan"], state["feedback"]
    if plan and not feedback:
        print(f"\nApproved in round {round_}")
        summary = f"כל הסוכנים אישרו, התוכנית מוכנה: {_describe(state, plan)}"
        trace = _add_event(state, "travel_agent", "approve", summary)
        return {"trace": trace, **_end_run(state, "approved")}
    if round_ >= MAX_ROUNDS:
        print(f"\nStopped: no approved plan after {MAX_ROUNDS} rounds")
        return _end_run(state, "stopped")

    if plan:
        who = ", ".join(HEBREW_NAMES[entry["agent"]] for entry in feedback)
        summary = f"מחזיר את התוכנית לתיקון, פסלו אותה: {who}"
        remember = {"last_plan": plan, "last_feedback": feedback, **_remember_plan(state)}
    else:
        # The last plan and its feedback (if there are any) stay as they are
        summary = "לא התקבלה תוכנית תקינה, מבקש לנסות שוב"
        remember = {}
    next_round = {**state, "round": round_ + 1}
    return {
        **remember,
        "round": round_ + 1,
        "trace": _add_event(next_round, "travel_agent", "revise", summary),
    }


def _remember_plan(state: State) -> dict:
    """Keep the last plan of the normal run for each destination, to explain it later."""
    if state["relaxes"] or not state["plan"]:
        return {}
    entry = {"plan": state["plan"], "feedback": state["feedback"]}
    return {"normal_plans": {**state["normal_plans"], state["plan"]["destination"]: entry}}


def _end_run(state: State, status: str) -> dict:
    """What to keep when a run ends: the normal one, or an alternative."""
    feedback = state["feedback"]
    if state["plan"] is None:
        feedback = feedback + state["last_feedback"]

    if state["relaxes"]:
        entry = {
            "relaxes": state["relaxes"],
            "destinations": state["destinations"],
            "approved": status == "approved",
            "plan": state["plan"],
            "feedback": feedback,
        }
        return {"status": status, "tried": [*state["tried"], entry]}
    if status == "approved":
        return {"status": status, "result": {"status": "feasible", "plan": state["plan"]}}
    return {"status": status, "normal_feedback": feedback, **_remember_plan(state)}


# ---------- The steps of the alternatives ----------


def node_find_alternatives(state: State) -> dict:
    """List the alternatives that are worth trying. Each one gives up one rule."""
    print("\nNo approved plan. Looking for alternatives that give up one rule")
    answers = dict(state["rules_answers"])
    for relax in ("abroad_only", "passport"):
        result = AGENTS["rules"]({"scenario_id": state["scenario_id"], "relaxes": [relax]})
        answers[relax] = result["destinations"]
    allowed = _allowed(answers[""])

    def only_with(relax):
        """The destinations that are allowed only if this rule is given up."""
        return [code for code in _allowed(answers[relax]) if code not in allowed]

    to_try = []

    def add(relax, destinations, traveler_ids=None):
        to_try.append(
            {"relax": relax, "destinations": destinations, "traveler_ids": traveler_ids}
        )

    # More money helps only if money was the problem
    if allowed and any(entry["agent"] == "budget" for entry in state["normal_feedback"]):
        add("budget", allowed)
    if only_with("abroad_only"):
        add("abroad_only", only_with("abroad_only"))
    # In these destinations only passports are the problem. Different travelers can be
    # blocked in each one, so each destination is an alternative of its own.
    everyone = [t["id"] for t in load_all(state["scenario_id"])["scenario"]["travelers"]]
    for code in only_with("passport"):
        going = [t for t in everyone if t not in answers[""][code]["blocked_travelers"]]
        if going:
            add("everyone_travels", [code], going)
    if only_with(LAST_RESORT):
        add(LAST_RESORT, only_with(LAST_RESORT))

    names = ", ".join(entry["relax"] for entry in to_try) or "nothing to try"
    print(f"  {names}")
    return {"rules_answers": answers, "to_try": to_try}


def node_next_alternative(state: State) -> dict:
    """Start a run for the next alternative, if there is one."""
    to_try = state["to_try"]
    approved = [entry for entry in state["tried"] if entry["approved"]]
    if len(approved) >= tools.MIN_ALTERNATIVES:
        to_try = [entry for entry in to_try if entry["relax"] != LAST_RESORT]
    if not to_try:
        return {"to_try": [], "status": "stopped"}

    alternative = to_try[0]
    relax, traveler_ids = alternative["relax"], alternative["traveler_ids"]
    number = len(state["tried"]) + 1
    print(f"\n--- Alternative {number}: gives up {relax} ---")

    data = load_all(state["scenario_id"])
    summary = f"מחפש תוכנית. יעדים: {_cities(data, alternative['destinations'])}"
    home = _staying_home(data, traveler_ids)
    if home:
        summary += f". לא נוסעים: {', '.join(home)}"
    run = {
        **NEW_RUN,
        "title": f"חלופה {number} (ויתור על {RELAXES[relax][0]})",
        "relaxes": [relax],
        "traveler_ids": traveler_ids,
        "destinations": alternative["destinations"],
    }
    trace = _add_event({**state, **run}, "travel_agent", "propose", summary)
    return {**run, "to_try": to_try[1:], "trace": trace}


def node_escalate(state: State) -> dict:
    """Ask the human to choose, if there are enough approved alternatives."""
    approved = [entry for entry in state["tried"] if entry["approved"]]
    alternatives = [
        {
            # The alternatives have no status of their own
            **{key: value for key, value in entry["plan"].items() if key != "status"},
            "relaxes": entry["relaxes"],
        }
        for entry in approved
    ]
    check = tools.alternatives_complete(alternatives)
    if not check["ok"]:
        print(f"\nCannot ask the human: {check['reason']}")
        return {"result": {"status": "failed", "plan": None, "missing": check["reason"]}}

    data = load_all(state["scenario_id"])
    question = _question(alternatives, data)
    plan = {
        "scenario_id": state["scenario_id"],
        "status": "infeasible",
        "violated_constraints": _violated_constraints(state, data),
        "alternatives": alternatives,
        "question_for_human": question,
    }
    # This event is about all the alternatives, so it has no title
    trace = _add_event({**state, "title": ""}, "travel_agent", "escalate", question)
    return {"trace": trace, "result": {"status": "infeasible", "plan": plan}}


def _violated_constraints(state: State, data: dict) -> list:
    """For each destination, one short Hebrew sentence: why it does not work."""
    names = {t["id"]: t["name"] for t in data["scenario"]["travelers"]}
    sentences = []
    for code, info in state["rules_answers"][""].items():
        parts = []
        if not info["allowed"]:
            # A reason that disappears when abroad_only is given up is about abroad_only
            still = state["rules_answers"]["abroad_only"][code]["reason"].split("; ")
            if any(reason not in still for reason in info["reason"].split("; ")):
                parts.append("היעד לא בחו\"ל, והתרחיש דורש טיול בחו\"ל")
            parts += [
                f"הדרכון של {names[traveler_id]} לא תקף ליעד הזה"
                for traveler_id in info["blocked_travelers"]
            ]
            parts = parts or ["היעד לא מותר בתרחיש הזה"]
        elif code in state["normal_plans"]:
            parts = _plan_problems(state["normal_plans"][code], data)
        else:
            parts = ["לא התקבלה תוכנית ליעד הזה"]
        sentences.append(f"{_city(data, code)}: {', '.join(parts)}")
    return sentences


def _plan_problems(entry: dict, data: dict) -> list:
    """Why the last plan to a destination was not approved, in short Hebrew texts."""
    scenario = data["scenario"]
    agents = [feedback["agent"] for feedback in entry["feedback"]]
    parts = []
    if "budget" in agents:
        cost = tools.plan_cost(entry["plan"], data)
        limit = scenario["group_budget_ils"]
        if cost["total"] > limit:
            parts.append(
                f"העלות בתוכנית האחרונה היא {_money(cost['total'])} ש\"ח, "
                f"מעל תקציב הקבוצה ({_money(limit)} ש\"ח)"
            )
        for traveler in scenario["travelers"]:
            limit = traveler["personal_budget_ils"]  # None means no personal limit
            share = cost["per_traveler"].get(traveler["id"], 0)
            if limit is not None and share > limit:
                parts.append(
                    f"החלק של {traveler['name']} בתוכנית האחרונה הוא {_money(share)} ש\"ח, "
                    f"מעל התקציב האישי ({_money(limit)} ש\"ח)"
                )
    if "rules" in agents:
        parts.append("התוכנית האחרונה לא עמדה בחוקים (מסמכים, תחבורה או שעות פתיחה)")
    if "accessibility" in agents:
        parts.append("התוכנית האחרונה לא התאימה לכל המטיילים")
    return parts or ["התוכנית האחרונה לא אושרה"]


def _question(alternatives: list, data: dict) -> str:
    """The question for the human. The AI writes it, or the code if the AI's is not good."""
    facts = [
        {
            "city": _city(data, plan["destination"]),
            "total_cost_ils": round(plan["budget"]["total"]),
            "gives_up": RELAXES[plan["relaxes"][0]][0],
            "stays_home": _staying_home(data, plan["traveler_ids"]),
        }
        for plan in alternatives
    ]
    try:
        # ensure_ascii=False keeps Hebrew readable
        answer = llm.ask(
            json.dumps({"alternatives": facts}, ensure_ascii=False),
            system=PROMPT_FILE.read_text(encoding="utf-8"),
            agent="travel_agent",
        )
        question = json.loads(llm.strip_fences(answer))["question"]
        problem = _bad_question(question, facts)
    except Exception as error:
        # Only the error type is shown, because the message may have private details
        problem = f"the AI call failed ({type(error).__name__})"
    if not problem:
        return " ".join(question.split())

    print(f"\n  travel_agent: the code writes the question, because {problem}")
    texts = []
    for fact in facts:
        text = f"{fact['city']} בעלות {_money(fact['total_cost_ils'])} ש\"ח"
        text += f", בוויתור על {fact['gives_up']}"
        if fact["stays_home"]:
            text += f" (לא נוסעים: {', '.join(fact['stays_home'])})"
        texts.append(text)
    return f"אין תוכנית שעומדת בכל הכללים. באיזו חלופה לבחור: {', או '.join(texts)}?"


def _bad_question(question, facts: list) -> str | None:
    """Say what is wrong with the AI's question, or None if it can be used."""
    if not isinstance(question, str) or not question.strip():
        return "the AI's question is empty"
    # Every ID in the data has English letters, and a Hebrew question needs none
    if re.search(r"[A-Za-z]", question):
        return "the AI's question has an ID or English words"
    if question.count("?") != 1:
        return "the AI's question does not have exactly one question mark"
    costs = {fact["total_cost_ils"] for fact in facts}
    for number in re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", question):
        if float(number.replace(",", "")) not in costs:
            return f"the AI's question has a number that is not in the facts ({number})"
    return None


# ---------- The graph ----------


def _build_graph():
    """Connect the steps. The small functions here choose the next step."""
    graph = StateGraph(State)
    graph.add_node("check_destinations", node_check_destinations)
    graph.add_node("itinerary", node_itinerary)
    for agent in CHECKERS:
        graph.add_node(agent, _checker_node(agent))
    graph.add_node("decide", node_decide)
    graph.add_node("find_alternatives", node_find_alternatives)
    graph.add_node("next_alternative", node_next_alternative)
    graph.add_node("escalate", node_escalate)

    def after_destinations(state: State) -> str:
        return "itinerary" if state["status"] == "running" else "find_alternatives"

    def after_itinerary(state: State) -> str:
        # Without a plan there is nothing to check
        return CHECKERS[0] if state["plan"] else "decide"

    def after_decide(state: State) -> str:
        if state["status"] == "running":
            return "itinerary"  # a new round
        if state["relaxes"]:
            return "next_alternative"
        return END if state["status"] == "approved" else "find_alternatives"

    def after_next(state: State) -> str:
        return "itinerary" if state["status"] == "running" else "escalate"

    graph.add_edge(START, "check_destinations")
    graph.add_conditional_edges(
        "check_destinations", after_destinations, ["itinerary", "find_alternatives"]
    )
    graph.add_conditional_edges("itinerary", after_itinerary, [CHECKERS[0], "decide"])
    # Each checker goes to the next one, also after a VETO. The last goes to decide.
    for agent, next_step in zip(CHECKERS, [*CHECKERS[1:], "decide"]):
        graph.add_edge(agent, next_step)
    graph.add_conditional_edges(
        "decide", after_decide, ["itinerary", "next_alternative", "find_alternatives", END]
    )
    graph.add_edge("find_alternatives", "next_alternative")
    graph.add_conditional_edges("next_alternative", after_next, ["itinerary", "escalate"])
    graph.add_edge("escalate", END)
    return graph.compile()


GRAPH = _build_graph()
