"""Runs the whole team on one or more scenarios.

Usage: python main.py s2
       python main.py s1 s2 s3

If the plan is approved, it saves two files in your_solution/outputs/:
trip_plan_<id>.json and trace_<id>.json
If not, it saves nothing and prints what is still wrong.
"""

import argparse
import json
import sys
from pathlib import Path

from data_loader import SCENARIOS_DIR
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


def run(scenario_id: str) -> bool:
    """Run one scenario and save the result. Return True if the plan was approved."""
    print(f"\n===== Scenario {scenario_id} =====")
    result = travel_agent(scenario_id)
    plan_name, trace_name = f"trip_plan_{scenario_id}.json", f"trace_{scenario_id}.json"

    if result["approved"]:
        save(plan_name, result["plan"])
        save(trace_name, result["trace"])
        return True

    print("Not approved, nothing was saved. Still wrong:")
    for entry in result["feedback"]:
        print(f"  {entry['agent']}:")
        for reason in entry["reason"].split("; "):
            print(f"    - {reason}")
    if (OUTPUTS_DIR / plan_name).exists():
        print(f"Note: {plan_name} in the outputs folder is from an earlier run.")
    return False


def main() -> None:
    available = sorted(path.stem for path in SCENARIOS_DIR.glob("*.json"))
    parser = argparse.ArgumentParser(description="Plan trips with the whole team.")
    parser.add_argument("scenario_ids", nargs="+", choices=available, metavar="scenario_id",
                        help=f"one or more of: {', '.join(available)}")
    scenario_ids = list(dict.fromkeys(parser.parse_args().scenario_ids))  # no duplicates

    results = {scenario_id: run(scenario_id) for scenario_id in scenario_ids}

    print("\n===== Summary =====")
    for scenario_id, approved in results.items():
        print(f"{scenario_id}: {'approved' if approved else 'NOT approved'}")


if __name__ == "__main__":
    # The Windows terminal may not use UTF-8 by default, and the data has Hebrew
    sys.stdout.reconfigure(encoding="utf-8")
    main()
