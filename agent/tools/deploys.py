"""get_recent_deploys: list recent deployments, newest first."""
from datetime import timedelta

from ..data import load_json, parse_ts, reference_time


def get_recent_deploys(service: str = "", hours: int = 48, limit: int = 10) -> str:
    deploys = load_json("deploys.json")
    now = reference_time()
    cutoff = now - timedelta(hours=max(1, int(hours)))
    limit = max(1, min(int(limit), 20))

    picked = []
    for d in deploys:
        if service and d["service"].lower() != service.strip().lower():
            continue
        t = parse_ts(d["time"])
        if t < cutoff or t > now + timedelta(minutes=1):
            continue
        picked.append((t, d))
    picked.sort(key=lambda x: x[0], reverse=True)

    if not picked:
        return f"No deploys found in the last {hours} hours" + (f" for {service}." if service else ".")

    lines = [f"{min(len(picked), limit)} deploys, newest first (times UTC, latest log is {now:%Y-%m-%d %H:%M}):"]
    for t, d in picked[:limit]:
        prev = f", previous deploy #{d['previous_deploy_id']}" if "previous_deploy_id" in d else ""
        files = ", ".join(d.get("files_changed", [])) or "n/a"
        lines.append(f"#{d['id']} {d['service']} {d['version']} at {t:%Y-%m-%d %H:%M} by {d['author']} "
                     f"[{d['status']}{prev}]: \"{d['commit']}\" (files: {files})")
    return "\n".join(lines)


GET_RECENT_DEPLOYS_SCHEMA = {
    "type": "function",
    "function": {
        "name": "get_recent_deploys",
        "description": "List recent deployments (newest first) with author, commit message and files changed.",
        "parameters": {
            "type": "object",
            "properties": {
                "service": {"type": "string", "description": "Only this service: checkout, payments or inventory"},
                "hours": {"type": "integer", "description": "Look back this many hours (default 48)"},
                "limit": {"type": "integer", "description": "Max deploys to return (default 10)"},
            },
            "required": [],
        },
    },
}
