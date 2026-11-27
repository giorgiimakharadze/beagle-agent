"""How Beagle's work reads to a person: step titles and the final result. Shared by the web page and the terminal."""
import re

STEPS = {  # what each tool call means, in words a reviewer reads at a glance
    "search_logs": "Searched the logs", "get_recent_deploys": "Checked recent deploys", "get_metrics": "Read the metrics",
    "search_traces": "Looked at request traces", "read_file": "Opened a source file", "propose_patch": "Wrote a code fix",
    "rollout_undo": "Asked to roll back a deploy",
}

RESULT_FIELDS = {  # the agent's six answer lines, in reading order, with names a reviewer understands
    "Root cause": "What went wrong", "Proposed action": "Recommended action",
    "After the action": "After the action", "Evidence": "Evidence",
    "Confidence": "Confidence", "Deploy match": "Caused by a recent deploy?", "One clear cause": "Single clear cause?",
}


def step_title(n: int, name: str, args: dict) -> str:
    details = ", ".join(str(v) for k, v in args.items() if k in ("service", "level", "query", "status", "path") and v)
    return f"Step {n} · {STEPS.get(name, name)}" + (f" ({details})" if details else "")


def format_result(text: str) -> str:
    """The six-line answer as a short report: cause and action first, friendly names, any extra notes last."""
    parts = re.split(r"(?mi)^\s*(deploy match|one clear cause|root cause|evidence|confidence|proposed action|after the action):", text)
    if len(parts) < 3:  # not in the six-line format: show it as it came
        return "### Result\n" + text.strip()
    found = {key.capitalize(): value.strip() for key, value in zip(parts[1::2], parts[2::2])}
    lines = [f"**{name}{'' if name.endswith('?') else ':'}** {found[key][:1].upper()}{found[key][1:]}"
             for key, name in RESULT_FIELDS.items() if key in found]
    notes = parts[0].strip()  # some models write a summary before the six lines
    return "### Result\n" + "\n\n".join(lines) + (f"\n\n---\n{notes}" if notes else "")
