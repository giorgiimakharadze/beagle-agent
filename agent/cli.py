"""beagle: the on-call agent in your terminal.

  beagle scenarios                                   list the demo incidents
  beagle investigate 01                              investigate a demo incident, step by step
  beagle diagnose "pod crashes" --logs crash.log --file deployment.yaml
  kubectl logs my-pod | beagle diagnose "pod crashes"
  beagle review Dockerfile                           check a file for problems
  beagle generate "workflow that runs pytest" --out .github/workflows/ci.yml
  beagle web                                         start the web page

Model settings come from the same environment variables as the web page (LLM_URL, LLM_MODEL, LLM_API_KEY, ...).
"""
import argparse
import sys
from pathlib import Path

import openai
from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.syntax import Syntax

from . import config, loop
from .diagnose import diagnose
from .generate import generate
from .report import format_result, step_title
from .safety import dispatch as safety

console = Console()


def _read(path: str) -> str:
    """A file the user names, or "-" for standard input."""
    return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8", errors="replace")


def cmd_scenarios(args) -> None:
    for name in config.scenarios():
        console.print(f"[bold]{name[:2]}[/bold]  {escape(config.scenario_info(name)['title'])}  [dim]{name}[/dim]")


def cmd_investigate(args) -> None:
    name = config.find_scenario(args.scenario)
    if not name:
        sys.exit(f"No scenario '{args.scenario}'. Run 'beagle scenarios' to see them.")
    alert = config.scenario_info(name)["text"]
    console.print(f"[bold red]{escape(alert)}[/bold red]\n")
    steps, inner, quiet = [0], loop.dispatch, loop.console.quiet
    scenario = config.CURRENT_SCENARIO.set(name)

    def traced(tool, tool_args, approve):  # each step in plain words, with the first line of what it found
        out = inner(tool, tool_args, approve)
        steps[0] += 1
        lines = out.removeprefix("<log_data>\n").splitlines()
        diff = tool == "propose_patch" and len(lines) > 1  # the fix is the point: show the whole diff, not a summary
        width = None if tool == "rollout_undo" else 110  # a rollback's line carries its verdict: never cut it
        console.print(f"[green]{escape(step_title(steps[0], tool, tool_args))}[/green]  "
                      f"[dim]{escape(lines[0][:width] if lines and not diff else '')}[/dim]")
        if diff:
            # word_wrap: the test result line is long, and its "after: ..." part is the point
            console.print(Syntax("\n".join(lines).removesuffix("</log_data>").rstrip(), "diff", word_wrap=True))
        return out

    loop.dispatch, loop.console.quiet = traced, True
    try:
        answer = loop.run(alert, model=loop.call_model, approve=safety.ask_user)
    finally:  # put back everything this command changed
        loop.dispatch, loop.console.quiet = inner, quiet
        config.CURRENT_SCENARIO.reset(scenario)
    console.print()
    console.print(Markdown(format_result(answer)))


def cmd_diagnose(args) -> None:
    logs = _read(args.logs) if args.logs else ""
    if not args.logs and not sys.stdin.isatty():  # piped input (kubectl logs x | beagle diagnose ...) counts as the logs
        # Git Bash and scripts also look "piped" with nothing coming: say what it waits for, so it never looks frozen.
        print("Reading logs from standard input... (nothing to pipe? press Ctrl+D, or Ctrl+Z then Enter on Windows)",
              file=sys.stderr)
        logs = sys.stdin.read()
    file_text = _read(args.file) if args.file else ""
    console.print(Markdown(diagnose(args.problem, logs, Path(args.file).name if args.file else "", file_text)))


def cmd_review(args) -> None:
    name = Path(args.file).name
    request = f"Please check this file: {name}. Nothing is failing; I want a review."
    console.print(Markdown(diagnose(request, "", name, _read(args.file))))


def cmd_generate(args) -> None:
    out = Path(args.out) if args.out else None
    result = generate(args.request, out.as_posix() if out else "", _read(args.context) if args.context else "")
    if not result.code:  # the notes say why, e.g. the provider's safety filter blocked the request
        sys.exit("\n".join(part for part in (result.notes, result.check) if part))
    console.print(Syntax(result.code, Syntax.guess_lexer(out.name if out else "", result.code), line_numbers=True))
    if result.notes:
        console.print(Markdown(result.notes))
    ok = result.check.startswith(("Checked", "Fixed"))
    console.print(f"[{'green' if ok else 'yellow'}]{escape(result.check)}[/]")
    if out:  # nothing is written without a yes, and an existing file gets an explicit warning
        question = f"{out} exists. Overwrite it?" if out.exists() else f"Save to {out}?"
        if input(f"\n{question} [y/N] ").strip().lower() == "y":
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(result.code, encoding="utf-8")
            console.print(f"Saved {out}.")
        else:
            console.print("Not saved.")


def cmd_web(args) -> None:
    import app  # gradio is heavy: load it only for this command
    app.main()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="beagle",
                                     description="Beagle, your on-call agent. Sniffs out the cause, waits for your nod.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("scenarios", help="list the demo incidents").set_defaults(run=cmd_scenarios)
    p = sub.add_parser("investigate", help="investigate a demo incident step by step")
    p.add_argument("scenario", help="its number or name, e.g. 01")
    p.set_defaults(run=cmd_investigate)
    p = sub.add_parser("diagnose", help="diagnose your own problem from logs and a file")
    p.add_argument("problem", help='what is wrong, e.g. "my container keeps restarting"')
    p.add_argument("--logs", help="a log file, or - for standard input (piped logs are read automatically)")
    p.add_argument("--file", help="a config file to include, e.g. Dockerfile")
    p.set_defaults(run=cmd_diagnose)
    p = sub.add_parser("review", help="check a file for problems")
    p.add_argument("file", help="e.g. Dockerfile")
    p.set_defaults(run=cmd_review)
    p = sub.add_parser("generate", help="write a new file: CI pipeline, Terraform, Dockerfile, ...")
    p.add_argument("request", help='what you need, e.g. "GitHub Actions workflow that runs pytest on every push"')
    p.add_argument("--out", help="where to save it (asks first), e.g. .github/workflows/ci.yml")
    p.add_argument("--context", help="an existing file to build on, e.g. Dockerfile")
    p.set_defaults(run=cmd_generate)
    sub.add_parser("web", help="start the web page").set_defaults(run=cmd_web)

    args = parser.parse_args(argv)
    try:
        args.run(args)
    except openai.APIConnectionError:
        sys.exit("Can't reach the model. Start the model server (or set LLM_URL) and try again.")
    except OSError as e:
        sys.exit(f"Can't read {e.filename}: {e.strerror}" if e.filename else str(e))
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
