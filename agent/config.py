"""Where the demo data lives and which scenario is active."""
import os
from contextvars import ContextVar
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = PROJECT_ROOT / "demo" / "scenarios"
DEFAULT_SCENARIO = "01_bad_deploy"
# The web app runs several reviewers at once, one thread each: a per-thread scenario, not the shared env var.
CURRENT_SCENARIO: ContextVar[str | None] = ContextVar("scenario", default=None)


def scenario_name() -> str:
    return CURRENT_SCENARIO.get() or os.environ.get("SCENARIO", DEFAULT_SCENARIO)


def scenario_dir() -> Path:
    path = SCENARIOS_DIR / scenario_name()
    if not path.is_dir():
        raise FileNotFoundError(f"Scenario folder not found: {path}")
    return path
