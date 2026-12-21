"""Runs one agent alone on its test input, and saves what it returned.

Usage: python run_agent_test.py budget

It reads  your_solution/stage3-agents/<agent>/test_input.json
and writes your_solution/stage3-agents/<agent>/test_output.json

Each agent is a function with the same name as its file: agents/<agent>.py
"""

import argparse
import importlib
import json
import sys
from pathlib import Path

from data_loader import read_json

HERE = Path(__file__).resolve().parent
AGENTS_CODE_DIR = HERE / "agents"
TESTS_DIR = HERE.parent / "stage3-agents"


def main() -> None:
    # Files like __init__.py are not agents
    names = sorted(p.stem for p in AGENTS_CODE_DIR.glob("*.py") if not p.stem.startswith("_"))
    parser = argparse.ArgumentParser(description="Test one agent alone.")
    parser.add_argument("agent_name", choices=names)
    name = parser.parse_args().agent_name

    # 1. Load the input
    input_path = TESTS_DIR / name / "test_input.json"
    if not input_path.is_file():
        raise SystemExit(f"Missing test input: {input_path}")
    state = read_json(input_path)

    # 2. Run the agent
    agent = getattr(importlib.import_module(f"agents.{name}"), name)
    result = agent(state)

    # 3. Save and print. ensure_ascii=False keeps Hebrew readable
    text = json.dumps(result, ensure_ascii=False, indent=2)
    output_path = input_path.with_name("test_output.json")
    output_path.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"Saved {output_path}")


if __name__ == "__main__":
    # The Windows terminal may not use UTF-8 by default, and the data has Hebrew
    sys.stdout.reconfigure(encoding="utf-8")
    main()
