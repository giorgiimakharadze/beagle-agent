"""Tool registry. dispatch() (safety layer) will only run tools listed here."""
from .actions import ROLLOUT_UNDO_SCHEMA, rollout_undo
from .deploys import GET_RECENT_DEPLOYS_SCHEMA, get_recent_deploys
from .logs import SEARCH_LOGS_SCHEMA, search_logs
from .source import PROPOSE_PATCH_SCHEMA, READ_FILE_SCHEMA, propose_patch, read_file
from .telemetry import GET_METRICS_SCHEMA, SEARCH_TRACES_SCHEMA, get_metrics, search_traces

TOOLS = {
    "search_logs": {"func": search_logs, "schema": SEARCH_LOGS_SCHEMA, "write": False},
    "get_recent_deploys": {"func": get_recent_deploys, "schema": GET_RECENT_DEPLOYS_SCHEMA, "write": False},
    "get_metrics": {"func": get_metrics, "schema": GET_METRICS_SCHEMA, "write": False},
    "search_traces": {"func": search_traces, "schema": SEARCH_TRACES_SCHEMA, "write": False},
    "read_file": {"func": read_file, "schema": READ_FILE_SCHEMA, "write": False},
    "propose_patch": {"func": propose_patch, "schema": PROPOSE_PATCH_SCHEMA, "write": False},
    "rollout_undo": {"func": rollout_undo, "schema": ROLLOUT_UNDO_SCHEMA, "write": True},
}


def tool_schemas() -> list[dict]:
    return [t["schema"] for t in TOOLS.values()]
