"""Read-only access to the active scenario's data files.

Only the files in ALLOWED_FILES can be opened. answer_key.json is deliberately
NOT in the list, so no tool can ever read the answers.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from . import config

ALLOWED_FILES = {"logs.jsonl", "metrics.json", "deploys.json", "traces.json", "scenario.json", "recovery.json"}


def data_path(filename: str) -> Path:
    if filename not in ALLOWED_FILES:
        raise ValueError(f"Access to '{filename}' is not allowed")
    return config.scenario_dir() / filename


def load_json(filename: str):
    with open(data_path(filename), encoding="utf-8") as f:
        return json.load(f)


def load_logs() -> list[dict]:
    with open(data_path("logs.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def parse_ts(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def reference_time() -> datetime:
    """'Now' for the demo = the newest log timestamp (the data is a frozen snapshot)."""
    rows = load_logs()
    return max(parse_ts(r["ts"]) for r in rows)


def source_path(rel: str) -> Path:
    """A file under the active scenario's source/ folder, and nothing outside it."""
    base = (config.scenario_dir() / "source").resolve()
    if not base.is_dir():
        raise FileNotFoundError("This scenario has no source code.")
    path = (base / rel).resolve()
    if not path.is_relative_to(base):
        raise ValueError(f"Access to '{rel}' is not allowed")
    if not path.is_file():
        raise FileNotFoundError(f"No such file: {rel}")
    return path
