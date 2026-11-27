"""The only door from the model to the tools.

Allowlist (the registry), approval gate for write tools, audit log, and data wrapping.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .. import config
from ..tools import TOOLS

# The container sets AUDIT_PATH=/dev/stdout, so the platform's log system (Azure Log Analytics) keeps the audit.
AUDIT_PATH = Path(os.environ.get("AUDIT_PATH") or config.PROJECT_ROOT / "audit.jsonl")


def ask_user(command: str) -> bool:
    return input(f"\nApprove this command?\n  {command}\n[y/N] ").strip().lower() == "y"


def _audit(tool: str, args, approval: str) -> None:
    row = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "tool": tool, "input": args, "approval": approval}
    with open(AUDIT_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def dispatch(name: str, args: dict, approve=ask_user) -> str:
    tool = TOOLS.get(name)
    if tool is None:
        _audit(name, args, "rejected: unknown tool")
        return f"Error: unknown tool '{name}'. Available: {', '.join(TOOLS)}."

    approval = "not needed"
    if tool["write"]:
        command = f"{name}({', '.join(f'{k}={v!r}' for k, v in args.items())})"
        ok = approve(command)  # True, False, or None: the loop held it back and no human was asked
        approval = "approved" if ok else "not run: sent together with other calls" if ok is None else "denied"
        if not ok:
            _audit(name, args, approval)
            return ("Not run: ask for a write action on its own, after reading these results." if ok is None
                    else "Action denied by user")

    _audit(name, args, approval)
    try:
        result = str(tool["func"](**args))
    except Exception as e:  # bad args from a small model must not crash the loop
        return f"Error: {type(e).__name__}: {e}"
    # Strip the closing tag so log text cannot break out of the data wrapper.
    return f"<log_data>\n{result.replace('</log_data>', '')}\n</log_data>"
