"""Loads the challenge data and one scenario from instructions_and_data/."""

import json
from pathlib import Path

# This file is in <repo>/your_solution/yourProjectCode/, so the repo root is 2 levels up.
REPO_ROOT = Path(__file__).resolve().parents[2]
INSTRUCTIONS_DIR = REPO_ROOT / "instructions_and_data"
DATA_DIR = INSTRUCTIONS_DIR / "data"
SCENARIOS_DIR = INSTRUCTIONS_DIR / "scenarios"


def read_json(path: Path):
    # utf-8 is needed for the Hebrew text (it is not the default on Windows)
    return json.loads(path.read_text(encoding="utf-8"))


def load_all(scenario_id: str) -> dict:
    """Return every data file, keyed by file name, plus the scenario.

    Example: {"hotels.json": ..., "rules.json": ..., "scenario": ...}
    """
    scenario_path = SCENARIOS_DIR / f"{scenario_id}.json"
    if not scenario_path.is_file():
        available = ", ".join(sorted(p.stem for p in SCENARIOS_DIR.glob("*.json")))
        raise FileNotFoundError(
            f"No scenario '{scenario_id}' in {SCENARIOS_DIR}. Available: {available}"
        )

    result = {path.name: read_json(path) for path in sorted(DATA_DIR.glob("*.json"))}
    result["scenario"] = read_json(scenario_path)
    return result
