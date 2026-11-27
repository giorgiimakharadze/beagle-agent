"""get_metrics and search_traces: compact summaries of metrics.json and traces.json."""
from ..data import load_json


def get_metrics(service: str = "") -> str:
    series = load_json("metrics.json")["services"]
    want = service.strip().lower()
    if want and want not in series:
        return f"Unknown service '{service}'. Services with metrics: {', '.join(sorted(series))}."
    lines, others = [], []
    for svc, points in series.items():
        summary, changed = [], []
        for key in points[0]:
            if key == "ts":
                continue
            base = points[0][key]
            peak = max(points, key=lambda p: p[key])
            # "changed" = doubled or halved vs the first point (from 0: above 1); smaller wobbles are noise
            moved = next((p for p in points if not base / 2 <= p[key] <= (base * 2 or 1)), None)
            when = f", changed at {moved['ts'][11:16]} (to {moved[key]})" if moved else ", steady"
            summary.append(f"  {key}: {base} -> {points[-1][key]} (peak {peak[key]} at {peak['ts'][11:16]}){when}")
            if moved:
                changed.append(f"{key} at {moved['ts'][11:16]}")
        if not want or svc == want:
            lines += [f"{svc} ({points[0]['ts'][11:16]}-{points[-1]['ts'][11:16]} UTC, one point per minute):", *summary]
        elif changed:  # a filtered view must not hide that a dependency moved at the same time
            others.append(f"{svc} {', '.join(changed)}")
    if others:
        lines.append(f"Other services that changed: {'; '.join(others)}")
    return "\n".join(lines)


def after_rollback(service: str) -> str:
    """Simulated: the service's error rate and latency once a rollback has settled. They recover only when the
    scenario's recovery.json lists the service; otherwise they stay as they were, so a wrong rollback fixes nothing.
    shortcut: get_metrics still shows the pre-rollback series; keep a per-run set of rolled-back services if the
    model ever needs to re-check metrics after acting."""
    last = load_json("metrics.json")["services"].get(service, [{}])[-1]
    try:
        healed = load_json("recovery.json").get(service, {})
    except FileNotFoundError:  # scenarios where no rollback helps have no recovery file
        healed = {}
    changes = ", ".join(f"{key} {last[key]} -> {healed.get(key, last[key])}"
                        for key in ("error_rate_percent", "p95_latency_ms") if key in last)
    verdict = "resolved" if healed else "not resolved: the rollback did not change the failing metrics"
    return f"Verification (simulated, metrics after the rollback): {changes}. {verdict}."


def search_traces(status: str = "", service: str = "", limit: int = 5) -> str:
    def find(status):
        return [t for t in load_json("traces.json")
                if (not status or t["status"] == status.strip().lower())
                and (not service or any(s["service"] == service.strip().lower() for s in t["spans"]))]

    traces, note = find(status), ""
    if not traces and status:  # slow-but-ok requests are a cause too: show them rather than nothing
        traces, note = find(""), f"No traces with status '{status}', so these are all traces matching the other filters.\n"
    if not traces:
        return "No traces matched. Try without the status/service filters."
    limit = max(1, min(int(limit), 20))
    errors = sum(t["status"] == "error" for t in traces)
    lines = [f"{len(traces)} traces ({errors} with errors), showing {min(len(traces), limit)}, errors first, then slowest. "
             "First span is the request; the rest are its steps in order."]
    for t in sorted(traces, key=lambda t: (t["status"] != "error", -t["spans"][0]["ms"]))[:limit]:
        spans = "; ".join(f"{s['service']}.{s['name']} {s['ms']}ms" + (f" ERROR {s['error']}" if "error" in s else "")
                          for s in t["spans"])
        lines.append(f"{t['trace_id']} {t['start'][11:19]} {t['version']} {t['status']}: {spans}")
    return note + "\n".join(lines)


GET_METRICS_SCHEMA = {
    "type": "function",
    "function": {
        "name": "get_metrics",
        "description": ("Per-service metrics (error rate, p95 latency, requests, cpu, memory): start -> end, "
                        "peak, and the minute each one changed. Use it to see when a problem started."),
        "parameters": {
            "type": "object",
            "properties": {"service": {"type": "string", "description": "checkout, payments or inventory (default: all)"}},
            "required": [],
        },
    },
}

SEARCH_TRACES_SCHEMA = {
    "type": "function",
    "function": {
        "name": "search_traces",
        "description": ("Request traces: each request's steps across services with time and errors. "
                        "Use it to see which service a failing or slow request was waiting on."),
        "parameters": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "description": "error or ok"},
                "service": {"type": "string", "description": "Only traces that touch this service"},
                "limit": {"type": "integer", "description": "Max traces to return (default 5)"},
            },
            "required": [],
        },
    },
}
