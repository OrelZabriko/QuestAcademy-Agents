"""The travel agent: manages the team, in rounds, until the plan is approved.

It does not plan or check anything itself. It decides who works when, passes the
messages between the agents, counts the rounds and keeps the trace. The agents
never call each other.

The flow is a LangGraph graph. Each function that starts with "node_" is one step:

    check_destinations -> itinerary -> rules -> budget -> accessibility -> decide
                              ^                                              |
                              +------------- a new round, after a VETO ------+

Run it: python main.py <scenario_id>
"""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from agents.accessibility import accessibility
from agents.budget import budget
from agents.itinerary import itinerary
from agents.rules import rules
from data_loader import load_all

MAX_ROUNDS = 3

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


class State(TypedDict):
    """What the graph remembers between the steps."""

    scenario_id: str
    round: int
    destinations: list  # the codes that the rules agent allowed
    plan: dict | None  # the plan of this round, None if there is no valid plan
    feedback: list  # what is wrong in this round, one entry for each VETO
    last_plan: dict | None  # the last plan that was checked, for the next round
    last_feedback: list  # the feedback on last_plan
    trace: list
    status: str  # "running", "approved" or "stopped"


def travel_agent(scenario_id: str) -> dict:
    """Plan one scenario with the whole team.

    Input: scenario_id.
    Output: plan, trace, approved, feedback.
        approved: True if all the checkers said OK.
        plan: the approved plan, or the last plan that was made (it can be None).
        feedback: what was still wrong in the last round, a list of
            {"agent", "reason", "problems", "suggestions"}. Empty if approved.
            If the last round gave no valid plan, the first entry says why, and
            the others are the problems of the last plan, which are not fixed.
        trace: a list of {"step", "agent", "action", "summary", "round"}.

    Example: travel_agent("<scenario_id>")
        -> {"plan": {...}, "trace": [...], "approved": True, "feedback": []}
    """
    final = GRAPH.invoke({
        "scenario_id": scenario_id,
        "round": 1,
        "destinations": [],
        "plan": None,
        "feedback": [],
        "last_plan": None,
        "last_feedback": [],
        "trace": [],
        "status": "running",
    })
    feedback = final["feedback"]
    if final["plan"] is None:
        feedback = feedback + final["last_feedback"]
    return {
        "plan": final["plan"] or final["last_plan"],
        "trace": final["trace"],
        "approved": final["status"] == "approved",
        "feedback": feedback,
    }


# ---------- Small internal helpers ----------


def _add_event(trace: list, agent: str, action: str, summary: str, round_: int) -> list:
    """Return the trace with one more event. The steps are 1, 2, 3..."""
    event = {
        "step": len(trace) + 1,
        "agent": agent,
        "action": action,
        "summary": summary,
        "round": round_,
    }
    return [*trace, event]


def _city(state: State, code: str) -> str:
    """The Hebrew name of a destination."""
    return load_all(state["scenario_id"])["rules.json"]["destinations"][code]["name"]


def _describe(state: State, plan: dict) -> str:
    """A plan in a few Hebrew words: where to, and how much it costs."""
    return f"{_city(state, plan['destination'])}, עלות {plan['budget']['total']:,.0f} ש\"ח"


def _feedback(agent: str, result: dict) -> dict:
    """The part of a VETO that goes back to the itinerary agent."""
    return {
        "agent": agent,
        "reason": result["reason"],
        # Not every agent returns both of these
        "problems": result.get("problems", []),
        "suggestions": result.get("suggestions", []),
    }


def _print_result(agent: str, title: str, reason: str | None, lines: list) -> None:
    """Show on the screen what an agent said. Its own trace lines are only here."""
    print(f"  {agent}: {title}")
    for piece in reason.split("; ") if reason else []:
        print(f"    - {piece}")
    for line in lines:
        # The VETO lines only repeat the reasons
        if not line.startswith(f"{agent}: VETO"):
            print(f"      {line}")


# ---------- The steps of the graph ----------


def node_check_destinations(state: State) -> dict:
    """Ask the rules agent where the group may go, before any planning."""
    print("\nBefore round 1: checking the destinations")
    trace = _add_event(
        state["trace"], "travel_agent", "propose", "פותח משימה ומחלק עבודה לסוכנים", 1
    )
    result = AGENTS["rules"]({"scenario_id": state["scenario_id"]})
    _print_result("rules", result["verdict"], result.get("reason"), result["trace"])

    allowed = [code for code, info in result["destinations"].items() if info["allowed"]]
    if not allowed:
        summary = f"פסילה: אין יעד שמותר לכל הקבוצה. {result['reason']}"
        return {
            "trace": _add_event(trace, "rules", "veto", summary, 1),
            "feedback": [_feedback("rules", result)],
            "status": "stopped",
        }

    summary = f"יעדים מותרים: {', '.join(_city(state, code) for code in allowed)}"
    banned = [code for code in result["destinations"] if code not in allowed]
    if banned:
        summary += f". יעדים פסולים: {', '.join(_city(state, code) for code in banned)}"
    return {
        "trace": _add_event(trace, "rules", "approve", summary, 1),
        "destinations": allowed,
    }


def node_itinerary(state: State) -> dict:
    """Ask the itinerary agent for a plan, or for a fix of the last plan."""
    round_ = state["round"]
    print(f"\nRound {round_} of {MAX_ROUNDS}")
    request = {"scenario_id": state["scenario_id"], "destinations": state["destinations"]}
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

    action = "propose" if round_ == 1 else "revise"
    return {
        "plan": plan,
        "feedback": feedback,
        "trace": _add_event(state["trace"], "itinerary", action, summary, round_),
    }


def _checker_node(agent: str):
    """Make the step of one checking agent. The three steps differ only in the agent."""

    def node(state: State) -> dict:
        result = AGENTS[agent]({"scenario_id": state["scenario_id"], "plan": state["plan"]})
        _print_result(agent, result["verdict"], result.get("reason"), result["trace"])
        if result["verdict"] == "OK":
            action, summary, feedback = "approve", APPROVED_TEXTS[agent], []
        else:
            action, summary = "veto", f"פסילה: {result['reason']}"
            feedback = [_feedback(agent, result)]
        return {
            "feedback": state["feedback"] + feedback,
            "trace": _add_event(state["trace"], agent, action, summary, state["round"]),
        }

    return node


def node_decide(state: State) -> dict:
    """End of a round: approve the plan, start a new round, or stop."""
    round_, plan, feedback = state["round"], state["plan"], state["feedback"]
    if plan and not feedback:
        print(f"\nApproved in round {round_}")
        summary = f"כל הסוכנים אישרו, התוכנית מוכנה: {_describe(state, plan)}"
        return {
            "status": "approved",
            "trace": _add_event(state["trace"], "travel_agent", "approve", summary, round_),
        }
    if round_ >= MAX_ROUNDS:
        print(f"\nStopped: no approved plan after {MAX_ROUNDS} rounds")
        return {"status": "stopped"}

    if plan:
        who = ", ".join(HEBREW_NAMES[entry["agent"]] for entry in feedback)
        summary = f"מחזיר את התוכנית לתיקון, פסלו אותה: {who}"
        remember = {"last_plan": plan, "last_feedback": feedback}
    else:
        # The last plan and its feedback (if there are any) stay as they are
        summary = "לא התקבלה תוכנית תקינה, מבקש לנסות שוב"
        remember = {}
    return {
        **remember,
        "round": round_ + 1,
        "trace": _add_event(state["trace"], "travel_agent", "revise", summary, round_ + 1),
    }


# ---------- The graph ----------


def _build_graph():
    """Connect the steps. The small functions here choose the next step."""
    graph = StateGraph(State)
    graph.add_node("check_destinations", node_check_destinations)
    graph.add_node("itinerary", node_itinerary)
    for agent in CHECKERS:
        graph.add_node(agent, _checker_node(agent))
    graph.add_node("decide", node_decide)

    def itinerary_or_end(state: State) -> str:
        return "itinerary" if state["status"] == "running" else END

    def check_or_decide(state: State) -> str:
        # Without a plan there is nothing to check
        return CHECKERS[0] if state["plan"] else "decide"

    graph.add_edge(START, "check_destinations")
    graph.add_conditional_edges("check_destinations", itinerary_or_end, ["itinerary", END])
    graph.add_conditional_edges("itinerary", check_or_decide, [CHECKERS[0], "decide"])
    # Each checker goes to the next one, also after a VETO. The last goes to decide.
    for agent, next_step in zip(CHECKERS, [*CHECKERS[1:], "decide"]):
        graph.add_edge(agent, next_step)
    graph.add_conditional_edges("decide", itinerary_or_end, ["itinerary", END])
    return graph.compile()


GRAPH = _build_graph()
