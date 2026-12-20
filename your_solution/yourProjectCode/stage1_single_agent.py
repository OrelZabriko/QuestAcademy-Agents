"""Stage 1: one AI call plans the whole trip.

Usage: python stage1_single_agent.py s2 [--provider claude]

The AI's answer is saved as it is, mistakes included. We do not fix or validate it.
"""

import argparse
import json
import re
from pathlib import Path

from data_loader import INSTRUCTIONS_DIR, load_all, read_json
from llm import ENV_VARS, ask

HERE = Path(__file__).resolve().parent
PROMPT_FILE = HERE / "prompts" / "single_agent.md"
SCHEMA_FILE = INSTRUCTIONS_DIR / "output-format" / "trip_plan.schema.json"
RUNS_DIR = HERE / "stage1_runs"


def to_text(value) -> str:
    # ensure_ascii=False keeps Hebrew readable instead of \u05d0 codes
    return json.dumps(value, ensure_ascii=False, indent=2)


def build_prompt(scenario_id: str) -> str:
    """Put the scenario, all the data files and the schema into one text."""
    data = load_all(scenario_id)
    scenario = data.pop("scenario")

    parts = [f"# Scenario\n{to_text(scenario)}"]
    for file_name, content in data.items():
        parts.append(f"# Data: {file_name}\n{to_text(content)}")
    parts.append(f"# trip_plan schema\n{to_text(read_json(SCHEMA_FILE))}")
    return "\n\n".join(parts)


def strip_fences(text: str) -> str:
    """Remove the ```json ... ``` wrapper that models often add around JSON."""
    text = text.strip()
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    return match.group(1) if match else text


def main() -> None:
    parser = argparse.ArgumentParser(description="Plan a trip with one AI call.")
    parser.add_argument("scenario_id", help="for example: s2")
    parser.add_argument("--provider", choices=list(ENV_VARS), help="default: LLM_PROVIDER in .env")
    args = parser.parse_args()

    # 1. Build the prompt and call the AI once
    system = PROMPT_FILE.read_text(encoding="utf-8")
    prompt = build_prompt(args.scenario_id)
    print(f"Asking the AI to plan {args.scenario_id}, this can take a few minutes...")
    answer = ask(prompt, system=system, provider=args.provider)

    # 2. Save the raw answer first, so we keep it even if it is not valid JSON
    RUNS_DIR.mkdir(exist_ok=True)
    raw_path = RUNS_DIR / f"raw_{args.scenario_id}.txt"
    plan_path = RUNS_DIR / f"trip_plan_{args.scenario_id}.json"
    raw_path.write_text(answer, encoding="utf-8")
    plan_path.unlink(missing_ok=True)  # don't leave a plan from an older run
    print(f"Saved {raw_path}")

    # 3. Parse the JSON and save the plan
    try:
        plan = json.loads(strip_fences(answer))
    except json.JSONDecodeError as error:
        raise SystemExit(f"The AI's answer is not valid JSON ({error}). See {raw_path}")
    plan_path.write_text(to_text(plan), encoding="utf-8")
    print(f"Saved {plan_path}")


if __name__ == "__main__":
    main()
