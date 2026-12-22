"""Runs the checking agents on a plan that another agent made. Saves nothing.

Usage: python check_plan.py itinerary
       python check_plan.py itinerary --fix

It reads the plan from your_solution/stage3-agents/<agent>/test_output.json and
prints OK or VETO, with the reasons, for each checking agent.
With --fix, a plan that got a VETO goes back to the itinerary agent for one fix
round. Then the new plan is checked too, and its changes and tradeoffs are printed.
"relaxes", "destinations" and "traveler_ids" come from the agent's test_input.json.

Note: on a VETO the checking agents also call the AI, like in a real run.
"""

import argparse
import sys
from pathlib import Path

from agents.accessibility import accessibility
from agents.budget import budget
from agents.itinerary import itinerary
from agents.rules import rules
from data_loader import read_json

TESTS_DIR = Path(__file__).resolve().parent.parent / "stage3-agents"
CHECKERS = [budget, rules, accessibility]


def check(plan: dict, relaxes: list | None) -> list:
    """Run every checking agent on the plan, and print the results.

    Output: the feedback for the itinerary agent, one entry for each VETO.
        An empty list means that all the agents said OK.
    """
    state = {"scenario_id": plan["scenario_id"], "plan": plan, "relaxes": relaxes}
    feedback = []
    for checker in CHECKERS:
        result = checker(state)
        print(f"{checker.__name__}: {result['verdict']}")
        if result["verdict"] != "OK":
            for reason in result["reason"].split("; "):
                print(f"  - {reason}")
            feedback.append({
                "agent": checker.__name__,
                "reason": result["reason"],
                # Not every agent returns both of these
                "problems": result.get("problems", []),
                "suggestions": result.get("suggestions", []),
            })

    answer = f"VETO from {len(feedback)} of {len(CHECKERS)} agents" if feedback else "OK from all"
    print(f"Plan to {plan.get('destination')}, total {_total(plan)}: {answer}")
    return feedback


def _total(plan: dict):
    """The total cost that is written in the plan, or None."""
    return (plan.get("budget") or {}).get("total")


def _lines(plan: dict) -> list:
    """Write a plan as short text lines, so two plans are easy to compare.

    Without the tradeoffs: the AI words them differently each time, and
    print_tradeoffs shows them.
    """

    def people(entry):
        # Sorted, so a different order of the same travelers is not a change
        return ", ".join(sorted(entry.get("traveler_ids") or []))

    lines = [f"destination {plan.get('destination')}"]
    for ticket in plan.get("transport") or []:
        lines.append(f"{ticket['date']} {ticket['transport_id']}: {people(ticket)}")
    for stay in plan.get("lodging") or []:
        for room in stay["rooms"]:
            lines.append(
                f"{stay['check_in']} to {stay['check_out']} {stay['hotel_id']}, "
                f"{room['room_type']} room: {people(room)}"
            )
    for day in plan.get("days") or []:
        for item in day["items"]:
            lines.append(
                f"{day['date']} {item['start']}-{item['end']} {item['activity_id']}: {people(item)}"
            )
    for document in plan.get("documents") or []:
        lines.append(f"document {document['doc_id']}: {people(document)}")
    return lines


def print_changes(old: dict, new: dict) -> None:
    """Print what is only in the old plan (-) and what is only in the new plan (+)."""
    old_lines, new_lines = _lines(old), _lines(new)
    removed = [line for line in old_lines if line not in new_lines]
    added = [line for line in new_lines if line not in old_lines]
    print(f"What changed (total {_total(old)} -> {_total(new)}):")
    for sign, lines in (("-", removed), ("+", added)):
        for line in lines:
            print(f"  {sign} {line}")
    if not removed and not added:
        print("  nothing")


def print_tradeoffs(plan: dict) -> None:
    """Print the wishes that the plan does not give, with the decision and the reason."""
    print("Tradeoffs in the new plan:")
    for tradeoff in plan.get("tradeoffs") or []:
        print(f"  {tradeoff.get('traveler_id')}:")
        for field in ("issue", "decision", "reason"):
            print(f"    {field}: {tradeoff[field]}")
    if not plan.get("tradeoffs"):
        print("  none")


def main() -> None:
    parser = argparse.ArgumentParser(description="Check the plan that an agent made.")
    parser.add_argument("agent_name", help="for example: itinerary")
    parser.add_argument("--fix", action="store_true", help="after a VETO, run one fix round")
    args = parser.parse_args()
    folder = TESTS_DIR / args.agent_name

    # 1. Load the plan, and the input it was made from
    output_path, input_path = folder / "test_output.json", folder / "test_input.json"
    if not output_path.is_file():
        raise SystemExit(f"Missing {output_path}. Run run_agent_test.py first.")
    output = read_json(output_path)
    plan = output.get("plan")
    if not plan:
        error = output.get("error", "no error text")
        raise SystemExit(f"There is no plan in {output_path}: {error}")
    test_input = read_json(input_path) if input_path.is_file() else {}
    relaxes = test_input.get("relaxes")

    # 2. Check the plan
    feedback = check(plan, relaxes)
    if not args.fix:
        return
    if not feedback:
        print("\nThere is nothing to fix.")
        return

    # 3. One fix round, with the same input as before plus the feedback
    print("\nFix round: sending the feedback to the itinerary agent...")
    result = itinerary({
        **test_input,
        "scenario_id": plan["scenario_id"],
        # Without a test input, only the destination of the plan is known
        "destinations": test_input.get("destinations") or [plan["destination"]],
        "traveler_ids": plan.get("traveler_ids"),
        "previous_plan": plan,
        "feedback": feedback,
    })
    for line in result["trace"]:
        print(f"  {line}")
    new_plan = result["plan"]
    if not new_plan:
        raise SystemExit(f"The fix round gave no plan: {result['error']}")

    # 4. Check the new plan, and show the difference
    print("\nChecking the new plan:")
    check(new_plan, relaxes)
    print()
    print_changes(plan, new_plan)
    print()
    print_tradeoffs(new_plan)


if __name__ == "__main__":
    # The Windows terminal may not use UTF-8 by default, and the data has Hebrew
    sys.stdout.reconfigure(encoding="utf-8")
    main()
