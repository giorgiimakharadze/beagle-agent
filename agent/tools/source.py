"""read_file and propose_patch: look at the scenario's code, and suggest a fix as a diff. Neither writes anything."""
import difflib

from ..data import source_path

MAX_LINES = 120


def read_file(path: str) -> str:
    lines = source_path(path).read_text(encoding="utf-8").splitlines()
    shown = [f"{i}: {line}" for i, line in enumerate(lines[:MAX_LINES], 1)]
    more = [f"... {len(lines) - MAX_LINES} more lines not shown"] if len(lines) > MAX_LINES else []
    return "\n".join(shown + more)


def propose_patch(path: str, line: int, new: str) -> str:
    """Replace one line (numbers as shown by read_file). A line the model sends without indentation keeps the old one."""
    lines = source_path(path).read_text(encoding="utf-8").splitlines()
    n = int(line)
    if not 1 <= n <= len(lines):
        return f"Error: line must be between 1 and {len(lines)}."
    old = lines[n - 1]
    patched = lines[:n - 1] + [new if new[:1].isspace() else old[:len(old) - len(old.lstrip())] + new] + lines[n:]
    diff = difflib.unified_diff(lines, patched, f"a/{path}", f"b/{path}", lineterm="")
    return "\n".join(diff) or "No change: the new line is the same as the old one."


READ_FILE_SCHEMA = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read a source file of the service, with line numbers. Use the path from a stack trace.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "e.g. checkout/pricing.py"}},
            "required": ["path"],
        },
    },
}

PROPOSE_PATCH_SCHEMA = {
    "type": "function",
    "function": {
        "name": "propose_patch",
        "description": "Show a fix as a diff for a human to review. Nothing is written to disk.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "e.g. checkout/pricing.py"},
                "line": {"type": "integer", "description": "Line number to replace, as shown by read_file"},
                "new": {"type": "string", "description": "The new text for that line"},
            },
            "required": ["path", "line", "new"],
        },
    },
}
