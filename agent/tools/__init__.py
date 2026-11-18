"""Tool registry. dispatch() (safety layer) will only run tools listed here."""
from .deploys import GET_RECENT_DEPLOYS_SCHEMA, get_recent_deploys
from .logs import SEARCH_LOGS_SCHEMA, search_logs

TOOLS = {
    "search_logs": {"func": search_logs, "schema": SEARCH_LOGS_SCHEMA, "write": False},
    "get_recent_deploys": {"func": get_recent_deploys, "schema": GET_RECENT_DEPLOYS_SCHEMA, "write": False},
}


def tool_schemas() -> list[dict]:
    return [t["schema"] for t in TOOLS.values()]
