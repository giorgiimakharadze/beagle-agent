"""The beagle terminal command."""
import io

import openai
import pytest

from agent import cli, diagnose as dg, loop


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr("agent.safety.dispatch.AUDIT_PATH", tmp_path / "audit.jsonl")


def scripted(*replies):
    it = iter(replies)
    seen = []

    def model(messages, tools=True):
        seen.append(list(messages))
        return next(it)
    model.seen = seen
    return model


def call(name, arguments):
    return {"content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": name, "arguments": arguments}}]}


def test_scenarios_lists_number_and_title(capsys):
    cli.main(["scenarios"])
    out = capsys.readouterr().out
    assert "01  Checkout error rate spike" in out and "07" in out


def test_investigate_shows_steps_in_words_and_asks_before_a_rollback(monkeypatch, capsys):
    monkeypatch.setattr(loop, "call_model", scripted(call("get_recent_deploys", '{"service": "checkout"}'),
                                                     call("rollout_undo", '{"service": "checkout"}'),
                                                     {"content": "Root cause: deploy #212\nProposed action: roll back checkout"}))
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or "n")
    cli.main(["investigate", "01"])
    out = capsys.readouterr().out
    assert "Step 1 · Checked recent deploys (checkout)" in out and "2 deploys, newest first" in out
    assert "rollout_undo(service='checkout')" in asked[0]  # the human was asked, and said no
    assert "What went wrong:" in out and "Action denied by user" in out


def test_investigate_unknown_scenario_says_how_to_list_them():
    with pytest.raises(SystemExit, match="beagle scenarios"):
        cli.main(["investigate", "99"])


def test_piped_logs_are_diagnosed_with_the_named_file(monkeypatch, tmp_path, capsys):
    (tmp_path / "Dockerfile").write_text("FROM node:20\nCMD node /app/server.js")
    stdin = io.StringIO("Error: Cannot find module '/app/server.js'")
    stdin.isatty = lambda: False
    monkeypatch.setattr("sys.stdin", stdin)
    model = scripted({"content": "**Likely cause:** wrong path"})
    monkeypatch.setattr(dg.loop, "call_model", model)
    cli.main(["diagnose", "container restarts", "--file", str(tmp_path / "Dockerfile")])
    sent = model.seen[0][1]["content"]
    assert "Cannot find module" in sent and "File Dockerfile:" in sent and "CMD node /app/server.js" in sent
    shown = capsys.readouterr()
    assert "Likely cause" in shown.out and "Reading logs from standard input" in shown.err  # the hint stays off stdout


def test_review_asks_for_a_review_not_a_failure(monkeypatch, tmp_path):
    (tmp_path / "main.tf").write_text('resource "x" "y" {}')
    model = scripted({"content": "**Verdict:** No problems found"})
    monkeypatch.setattr(dg.loop, "call_model", model)
    cli.main(["review", str(tmp_path / "main.tf")])
    assert "Nothing is failing; I want a review" in model.seen[0][1]["content"]


def test_a_missing_file_and_a_missing_model_get_plain_messages(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="Can't read .*nope.tf"):
        cli.main(["review", str(tmp_path / "nope.tf")])

    def down(messages, tools=True):
        raise openai.APIConnectionError(request=None)
    monkeypatch.setattr(dg.loop, "call_model", down)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with pytest.raises(SystemExit, match="Can't reach the model"):
        cli.main(["diagnose", "x", "--logs", "-"])
