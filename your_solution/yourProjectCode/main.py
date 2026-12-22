"""Runs the whole team on one or more scenarios.

Usage: python main.py s2
       python main.py s1 s2 s3

It saves two files in your_solution/outputs/: trip_plan_<id>.json and trace_<id>.json
- feasible: the plan was approved.
- infeasible: no plan keeps all the rules. The file has the alternatives and a
  question for the human, and they are also printed.
- failed: there are not enough approved alternatives. It saves nothing, and prints
  what is missing.
"""

import argparse
import json
import sys
from pathlib import Path

from data_loader import SCENARIOS_DIR, load_all
from travel_agent import travel_agent

OUTPUTS_DIR = Path(__file__).resolve().parent.parent / "outputs"


def save(name: str, content) -> None:
    """Save one JSON file in the outputs folder."""
    OUTPUTS_DIR.mkdir(exist_ok=True)
    path = OUTPUTS_DIR / name
    # ensure_ascii=False keeps Hebrew readable
    text = json.dumps(content, ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8")
    print(f"Saved {path}")


def print_feedback(feedback: list) -> None:
    """Print what each agent said is wrong."""
    for entry in feedback:
        print(f"    {entry['agent']}:")
        for reason in entry["reason"].split("; "):
            print(f"      - {reason}")


def print_alternatives(plan: dict) -> None:
    """Print the alternatives of an infeasible plan, and the question."""
    destinations = load_all(plan["scenario_id"])["rules.json"]["destinations"]
    print("\nNo plan keeps all the rules. Alternatives:")
    for alternative in plan["alternatives"]:
        code = alternative["destination"]
        print(
            f"  - gives up {', '.join(alternative['relaxes'])}: "
            f"{code} ({destinations[code]['name']}), cost {alternative['budget']['total']}"
        )
    print(f"Question: {plan['question_for_human']}")


def print_failure(result: dict) -> None:
    """Print why there is nothing to save."""
    print(f"\nNothing was saved: {result['missing']}")
    print("  The normal run, still wrong:")
    print_feedback(result["feedback"])
    for tried in result["tried"]:
        name = f"{', '.join(tried['relaxes'])} ({', '.join(tried['destinations'])})"
        answer = "approved" if tried["approved"] else "not approved"
        print(f"  Alternative that gives up {name}: {answer}")
        print_feedback(tried["feedback"])
    if not result["tried"]:
        print("  There was no alternative to try.")


def run(scenario_id: str) -> str:
    """Run one scenario and save the result. Return feasible, infeasible or failed."""
    print(f"\n===== Scenario {scenario_id} =====")
    result = travel_agent(scenario_id)
    plan_name, trace_name = f"trip_plan_{scenario_id}.json", f"trace_{scenario_id}.json"

    if result["status"] == "failed":
        print_failure(result)
        if (OUTPUTS_DIR / plan_name).exists():
            print(f"Note: {plan_name} in the outputs folder is from an earlier run.")
        return "failed"

    if result["status"] == "infeasible":
        print_alternatives(result["plan"])
    save(plan_name, result["plan"])
    save(trace_name, result["trace"])
    return result["status"]


def main() -> None:
    available = sorted(path.stem for path in SCENARIOS_DIR.glob("*.json"))
    parser = argparse.ArgumentParser(description="Plan trips with the whole team.")
    parser.add_argument("scenario_ids", nargs="+", choices=available, metavar="scenario_id",
                        help=f"one or more of: {', '.join(available)}")
    scenario_ids = list(dict.fromkeys(parser.parse_args().scenario_ids))  # no duplicates

    results = {scenario_id: run(scenario_id) for scenario_id in scenario_ids}

    print("\n===== Summary =====")
    for scenario_id, status in results.items():
        print(f"{scenario_id}: {status}")


if __name__ == "__main__":
    # The Windows terminal may not use UTF-8 by default, and the data has Hebrew
    sys.stdout.reconfigure(encoding="utf-8")
    main()
