"""get_metrics and search_traces: compact summaries of metrics.json and traces.json."""
from ..data import load_json


def get_metrics(service: str = "") -> str:
    series = load_json("metrics.json")["services"]
    if service and service.strip().lower() not in series:
        return f"Unknown service '{service}'. Services with metrics: {', '.join(sorted(series))}."
    lines = []
    for svc, points in series.items():
        if service and svc != service.strip().lower():
            continue
        lines.append(f"{svc} ({points[0]['ts'][11:16]}-{points[-1]['ts'][11:16]} UTC, one point per minute):")
        for key in points[0]:
            if key == "ts":
                continue
            base = points[0][key]
            peak = max(points, key=lambda p: p[key])
            # "changed" = doubled or halved vs the first point; smaller wobbles are noise
            moved = next((p for p in points if not base / 2 <= p[key] <= (base * 2 or 1)), None)  # from 0: above 1
            when = f", changed at {moved['ts'][11:16]} (to {moved[key]})" if moved else ", steady"
            lines.append(f"  {key}: {base} -> {points[-1][key]} (peak {peak[key]} at {peak['ts'][11:16]}){when}")
    return "\n".join(lines)


def search_traces(status: str = "", service: str = "", limit: int = 5) -> str:
    traces = [t for t in load_json("traces.json")
              if (not status or t["status"] == status.strip().lower())
              and (not service or any(s["service"] == service.strip().lower() for s in t["spans"]))]
    if not traces:
        return "No traces matched. Try without the status/service filters."
    limit = max(1, min(int(limit), 20))
    errors = sum(t["status"] == "error" for t in traces)
    lines = [f"{len(traces)} traces ({errors} with errors), showing {min(len(traces), limit)}. "
             "First span is the request; the rest are its steps in order."]
    for t in sorted(traces, key=lambda t: t["status"] != "error")[:limit]:  # errors first
        spans = "; ".join(f"{s['service']}.{s['name']} {s['ms']}ms" + (f" ERROR {s['error']}" if "error" in s else "")
                          for s in t["spans"])
        lines.append(f"{t['trace_id']} {t['start'][11:19]} {t['version']} {t['status']}: {spans}")
    return "\n".join(lines)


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
