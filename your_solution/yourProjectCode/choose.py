"""Saves the human's answer when no trip keeps all the rules. No AI calls.

Usage: python choose.py s4        shows the question and the alternatives
       python choose.py s4 ETH    chooses the trip to ETH
       python choose.py s4 2      chooses by its number in the list

It takes a trip that is already in outputs/trip_plan_<id>.json, and saves 2 new files:
- final_trips/final_trip_<id>.json: the decision and the chosen trip
- pages/final_trip_<id>.html: the same trip as a web page, see report.py
A new choice replaces the last one. The official results never change.
"""

import argparse
import json
import sys
from pathlib import Path

import report
import tools
from data_loader import SCENARIOS_DIR, load_all, read_json

FINAL_DIR = Path(__file__).resolve().parent / "final_trips"


def find_choice(choice: str, alternatives: list) -> dict:
    """Find one alternative by its number (from 1) or by its destination code."""
    if choice.isdecimal():
        if 1 <= int(choice) <= len(alternatives):
            return alternatives[int(choice) - 1]
        sys.exit(f"There is no alternative number {choice}. Choose 1 to {len(alternatives)}.")

    found = [a for a in alternatives if a["destination"] == choice.upper()]
    if len(found) == 1:
        return found[0]
    if found:
        sys.exit(f"There are {len(found)} trips to {choice.upper()}. Choose by number.")
    codes = ", ".join(dict.fromkeys(a["destination"] for a in alternatives))
    sys.exit(f"{choice} is not one of the alternatives. Choose one of: {codes}")


def show_options(scenario_id: str, plan: dict, data: dict) -> None:
    """Print the question and the alternatives, without saving anything."""
    destinations = data["rules.json"]["destinations"]
    print(plan["question_for_human"])
    for number, option in enumerate(plan["alternatives"], start=1):
        code = option["destination"]
        print(
            f"  {number}. {code} ({destinations[code]['name']}), "
            f"cost {option['budget']['total']}, gives up: {', '.join(option['relaxes'])}"
        )
    print(f"To choose: python choose.py {scenario_id} {plan['alternatives'][0]['destination']}")


def save_choice(scenario_id: str, option: dict, plan: dict, trace: list, data: dict) -> None:
    """Save the decision with the chosen trip, and make its page."""
    everyone = [t["id"] for t in data["scenario"]["travelers"]]
    option = {"traveler_ids": everyone, **option}
    decision = {
        "chosen_by": report.find_organizer(data),
        "question": plan["question_for_human"],
        "choice": option["destination"],
        "name": data["rules.json"]["destinations"][option["destination"]]["name"],
        "total": option["budget"]["total"],
        "relaxes": option["relaxes"],
        "gives_up": report.what_it_gives_up(option, data),
    }
    # Build the page first, so if something is wrong nothing is saved
    page = report.build_page(option, trace, data, decision)
    final = json.dumps({"decision": decision, "plan": option}, ensure_ascii=False, indent=2)
    files = {
        FINAL_DIR / f"final_trip_{scenario_id}.json": final + "\n",
        report.PAGES_DIR / f"final_trip_{scenario_id}.html": page,
    }

    print(f"Chosen: {decision['choice']} ({decision['name']}), cost {decision['total']}")
    print("Gives up:")
    for text in decision["gives_up"]:
        print(f"  - {text}")
    for path, text in files.items():
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"Saved {path}")


def main() -> None:
    available = sorted(path.stem for path in SCENARIOS_DIR.glob("*.json"))
    parser = argparse.ArgumentParser(description="Answer the team's question to the human.")
    parser.add_argument("scenario_id", choices=available, metavar="scenario_id",
                        help=f"one of: {', '.join(available)}")
    parser.add_argument("choice", nargs="?",
                        help="a destination code or a number. Leave it out to see the options.")
    args = parser.parse_args()

    plan_file = report.OUTPUTS_DIR / f"trip_plan_{args.scenario_id}.json"
    trace_file = report.OUTPUTS_DIR / f"trace_{args.scenario_id}.json"
    if not plan_file.exists() or not trace_file.exists():
        sys.exit(f"No saved result for {args.scenario_id}. "
                 f"Run first: python main.py {args.scenario_id}")

    plan, data = read_json(plan_file), load_all(args.scenario_id)
    if plan["status"] == "feasible":
        print(f"The trip of {args.scenario_id} is already approved, so there is nothing to choose.")
        return
    known = tools.ids_exist(plan, data)
    if not known["ok"]:
        sys.exit(f"Cannot use this result: {known['reason']}")

    if args.choice is None:
        show_options(args.scenario_id, plan, data)
    else:
        option = find_choice(args.choice, plan["alternatives"])
        save_choice(args.scenario_id, option, plan, read_json(trace_file), data)


if __name__ == "__main__":
    # The Windows terminal may not use UTF-8 by default, and the data has Hebrew
    sys.stdout.reconfigure(encoding="utf-8")
    main()
