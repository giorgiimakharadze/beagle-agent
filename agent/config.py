"""Where the demo data lives and which scenario is active."""
import json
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


def scenarios() -> list[str]:
    return sorted(p.name for p in SCENARIOS_DIR.iterdir() if p.is_dir())


def find_scenario(prefix: str) -> str | None:
    """A scenario by its number or full name: "02" -> "02_red_herring". Only names from the folder can come back."""
    return next((name for name in scenarios() if name.startswith(prefix)), None) if prefix else None


def scenario_info(name: str) -> dict:
    """The alert the agent sees: id, title, text."""
    return json.loads((SCENARIOS_DIR / name / "scenario.json").read_text(encoding="utf-8"))
