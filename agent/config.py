"""Where the demo data lives and which scenario is active."""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = PROJECT_ROOT / "demo" / "scenarios"
DEFAULT_SCENARIO = "01_bad_deploy"


def scenario_name() -> str:
    return os.environ.get("SCENARIO", DEFAULT_SCENARIO)


def scenario_dir() -> Path:
    path = SCENARIOS_DIR / scenario_name()
    if not path.is_dir():
        raise FileNotFoundError(f"Scenario folder not found: {path}")
    return path
