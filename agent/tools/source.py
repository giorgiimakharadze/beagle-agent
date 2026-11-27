"""read_file and propose_patch: look at the scenario's code, and suggest a fix as a diff. Neither writes anything.
A fix is tested in a temporary copy when the file has a check script next to it (check_<name>.py)."""
import difflib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import config
from ..data import source_path

MAX_LINES = 120
CHECK_TIMEOUT = 10  # seconds


def _limits() -> None:
    """POSIX only, in the child before the check starts: a runaway or memory-hungry fix can't take the app down."""
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 2**20, 512 * 2**20))


def run_check(check: Path, timeout: int = CHECK_TIMEOUT) -> tuple[bool, str]:
    """Run a check script against code a model wrote: isolated Python (-I), an empty environment so no key or
    password is visible, time and memory limits. Returns (passed?, the first failure or the summary line)."""
    env = {k: os.environ[k] for k in ("SYSTEMROOT",) if k in os.environ}  # Windows can't start Python without it
    try:
        run = subprocess.run([sys.executable, "-I", str(check)], cwd=check.parent, env=env, capture_output=True,
                             text=True, timeout=timeout, preexec_fn=_limits if os.name == "posix" else None)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout} s"
    lines = (run.stdout + run.stderr).strip().splitlines()
    failed = next((line for line in lines if line.startswith("FAIL")), "")
    summary = lines[-1] if lines else "no output"
    return run.returncode == 0, f"{failed} ({summary})" if failed else summary


def _test_fix(path: str, patched: list[str]) -> str:
    """Run the file's check before and after the patch, in a temporary copy of source/. "" when there's no check."""
    target = source_path(path)
    check = target.with_name(f"check_{target.stem}.py")
    if target.name.startswith("check_") or not check.is_file():  # a patch to the check itself would prove nothing
        return ""
    base = (config.scenario_dir() / "source").resolve()
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "source"
        shutil.copytree(base, copy)
        copied_check = copy / check.relative_to(base)
        _, before = run_check(copied_check)
        (copy / target.relative_to(base)).write_text("\n".join(patched) + "\n", encoding="utf-8")
        passed, after = run_check(copied_check)
    retry = "" if passed else " Call propose_patch again with a fix that passes."
    return f"\nTested the fix with {check.name}: before: {before} -> after: {after}.{retry}"


def read_file(path: str) -> str:
    lines = source_path(path).read_text(encoding="utf-8").splitlines()
    shown = [f"{i}: {line}" for i, line in enumerate(lines[:MAX_LINES], 1)]
    more = [f"... {len(lines) - MAX_LINES} more lines not shown"] if len(lines) > MAX_LINES else []
    return "\n".join(shown + more)


def propose_patch(path: str, line: int, new: str, end_line: int | None = None) -> str:
    """Replace lines line..end_line (numbers as shown by read_file; one line without end_line) with new, which may
    hold several lines. Code sent without indentation gets the replaced line's indentation on every line."""
    lines = source_path(path).read_text(encoding="utf-8").splitlines()
    n = int(line)
    end = n if end_line is None else int(end_line)
    if not 1 <= n <= end <= len(lines):
        return f"Error: lines must be between 1 and {len(lines)}, and end_line can't come before line."
    old = lines[n - 1]
    indent = "" if new[:1].isspace() else old[:len(old) - len(old.lstrip())]
    patched = lines[:n - 1] + [indent + part if part else part for part in new.splitlines() or [""]] + lines[end:]
    diff = "\n".join(difflib.unified_diff(lines, patched, f"a/{path}", f"b/{path}", lineterm=""))
    return diff + _test_fix(path, patched) if diff else "No change: the new line is the same as the old one."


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
                "line": {"type": "integer", "description": "First line to replace, as shown by read_file"},
                "end_line": {"type": "integer", "description": "Last line to replace (default: line). Use it for "
                                                               "fixes that span or add several lines"},
                "new": {"type": "string", "description": "The replacement code; may contain several lines"},
            },
            "required": ["path", "line", "new"],
        },
    },
}
