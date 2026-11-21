"""search_logs: filter logs and return a compact, grouped summary.

Repeated messages are collapsed into one line with a count, so a burst of 500
identical errors costs one line instead of 500 (important for a small context window).
"""
from ..data import load_logs, parse_ts, reference_time

SEVERITY = {"ALERT": 4, "ERROR": 3, "WARN": 2, "INFO": 1}
SHOW_FIELDS = ["status", "client", "version", "upstream", "stack", "deploy_id", "alert_id"]
MAX_MSG_CHARS = 300


def _short(text: str) -> str:
    return text if len(text) <= MAX_MSG_CHARS else text[:MAX_MSG_CHARS] + "..."


def search_logs(query: str = "", level: str = "", service: str = "",
                minutes: int | None = None, limit: int = 10) -> str:
    rows = load_logs()
    now = reference_time()
    limit = max(1, min(int(limit), 20))
    words = (query or "").lower().split()  # every word must appear somewhere in the line, in any order

    known = {r["service"].lower() for r in rows}
    if service and service.strip().lower() not in known:  # stops the model guessing auth, db, cache...
        return f"Unknown service '{service}'. Services with logs: {', '.join(sorted(known))}."

    def find(words):
        return [r for r in rows
                if (not level or r["level"].lower() == level.strip().lower())
                and (not service or r["service"].lower() == service.strip().lower())
                and (minutes is None or (now - parse_ts(r["ts"])).total_seconds() <= int(minutes) * 60)
                and all(w in " ".join(str(v) for v in r.values()).lower() for w in words)]

    matched, note = find(words), ""
    if not matched and words and (level or service or minutes is not None):
        # Small models reuse a query word on another service ("checkout" on payments): drop it rather than return nothing.
        matched, note = find([]), f"No lines matched '{query}', so these are all lines matching the other filters.\n"
    if not matched:
        return "No log lines matched. Try a broader query, or remove the level/service/minutes filters."

    groups: dict[tuple, dict] = {}
    for r in matched:
        g = groups.setdefault((r["level"], r["service"], r["msg"]), {"rows": []})
        g["rows"].append(r)

    ranked = sorted(groups.items(),
                    key=lambda kv: (-SEVERITY.get(kv[0][0], 0), -len(kv[1]["rows"]), kv[1]["rows"][0]["ts"]))
    chosen = sorted(ranked[:limit], key=lambda kv: kv[1]["rows"][0]["ts"])

    lines = [f"{len(matched)} matching log lines, {len(groups)} distinct messages "
             f"(showing {len(chosen)}). Times are UTC, latest log is {now:%H:%M:%S}."]
    for (lvl, svc, msg), g in chosen:
        rs = g["rows"]
        first, last = rs[0]["ts"][11:19], rs[-1]["ts"][11:19]
        when = first if len(rs) == 1 else f"{first}-{last} x{len(rs)}"
        extras = []
        for f in SHOW_FIELDS:
            vals = sorted({str(r[f]) for r in rs if f in r})
            if 1 <= len(vals) <= 3:
                extras.append(f"{f}={'|'.join(vals)}")
        suffix = f" [{', '.join(extras)}]" if extras else ""
        lines.append(f"{when} {lvl} {svc}: {_short(msg)}{suffix}")
    if len(groups) > len(chosen):
        lines.append(f"... {len(groups) - len(chosen)} more distinct messages not shown; "
                     "narrow with level, service, query or minutes.")
    return note + "\n".join(lines)


SEARCH_LOGS_SCHEMA = {
    "type": "function",
    "function": {
        "name": "search_logs",
        "description": ("Search application logs. Returns grouped, compact results (repeated messages "
                        "are counted). Use level='ERROR' first to find problems."),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Text to look for, e.g. 'KeyError' or 'timeout'"},
                "level": {"type": "string", "description": "ERROR, WARN, INFO or ALERT"},
                "service": {"type": "string", "description": "checkout, payments or inventory"},
                "minutes": {"type": "integer", "description": "Only the last N minutes of logs"},
                "limit": {"type": "integer", "description": "Max distinct messages to return (default 10)"},
            },
            "required": [],
        },
    },
}
