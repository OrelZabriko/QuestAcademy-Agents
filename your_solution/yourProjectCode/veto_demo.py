"""Demo: the team gets a plan with mistakes on purpose, and fixes it.

In the saved results of s1-s3 the first plan was approved, so they do not show how a
veto is fixed. This demo shows it: veto -> fix -> approve.

Usage: python veto_demo.py

- Round 1 uses veto_demo/bad_plan.json. We wrote the mistakes in it on purpose.
- Everything after that is real: the vetoes, the fix and the approval come from
  the same agents and the same flow as in main.py.

It saves veto_demo/fixed_plan.json and veto_demo/trace.json, only if the team fixed
the plan. It does not touch your_solution/outputs/. It calls the AI, so it costs money.
"""

import json
import sys
from pathlib import Path

import travel_agent as team
from data_loader import read_json

DEMO_DIR = Path(__file__).resolve().parent / "veto_demo"


def save(name: str, content) -> None:
    """Save one JSON file in the demo folder."""
    path = DEMO_DIR / name
    # ensure_ascii=False keeps Hebrew readable
    text = json.dumps(content, ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8")
    print(f"Saved {path}")


def main() -> None:
    bad_plan = read_json(DEMO_DIR / "bad_plan.json")
    real_itinerary = team.AGENTS["itinerary"]
    first_call = True

    def itinerary(state: dict) -> dict:
        """Give the bad plan in the first call. After that, use the real agent."""
        nonlocal first_call
        if first_call:
            first_call = False
            return {"plan": bad_plan, "trace": ["itinerary: DEMO, mistakes on purpose"]}
        return real_itinerary(state)

    team.AGENTS["itinerary"] = itinerary
    result = team.travel_agent(bad_plan["scenario_id"])

    if result["status"] != "feasible":
        print(f"\nThe team did not fix the plan. Status: {result['status']}. Nothing was saved.")
        return
    print("\nThe team fixed the plan, and all the agents approved it.")
    save("fixed_plan.json", result["plan"])
    save("trace.json", result["trace"])


if __name__ == "__main__":
    # The Windows terminal may not use UTF-8 by default, and the data has Hebrew
    sys.stdout.reconfigure(encoding="utf-8")
    main()
