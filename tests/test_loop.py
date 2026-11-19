import json

import pytest

from agent import loop


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENARIO", "01_bad_deploy")
    monkeypatch.setattr("agent.safety.dispatch.AUDIT_PATH", tmp_path / "audit.jsonl")


def tool_call(name="get_recent_deploys", arguments='{"service": "checkout"}', id="c1"):
    return {"content": "", "tool_calls": [{"id": id, "type": "function",
                                           "function": {"name": name, "arguments": arguments}}]}


def scripted(*replies):
    """A fake model that returns the given replies in order and records what it was shown."""
    seen, it = [], iter(replies)

    def model(messages):
        seen.append(list(messages))
        return next(it)
    model.seen = seen
    return model


def test_tool_result_goes_back_to_the_model_then_final_answer():
    model = scripted(tool_call(), {"content": "Root cause: deploy #212"})
    assert loop.run("alert", model) == "Root cause: deploy #212"
    tool_msg = model.seen[1][-1]
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "c1"
    assert tool_msg["content"].startswith("<log_data>") and "#212" in tool_msg["content"]


def test_malformed_tool_json_is_reported_and_the_model_can_retry():
    model = scripted(tool_call(arguments="{service: checkout"), tool_call(id="c2"), {"content": "done"})
    assert loop.run("alert", model) == "done"
    assert "not a valid JSON object" in model.seen[1][-1]["content"]
    assert model.seen[2][-1]["content"].startswith("<log_data>")


def test_loop_stops_at_the_step_cap():
    calls = []

    def model(messages):
        calls.append(1)
        return tool_call()
    assert loop.run("alert", model).startswith("Stopped after")
    assert len(calls) == loop.MAX_STEPS


def test_unknown_tool_does_not_crash_the_loop():
    model = scripted(tool_call(name="rm_rf", arguments=json.dumps({})), {"content": "ok"})
    assert loop.run("alert", model) == "ok"
    assert "unknown tool" in model.seen[1][-1]["content"]


def test_write_tool_goes_through_the_approve_callback():
    asked = []
    call = tool_call(name="rollout_undo", arguments='{"service": "checkout"}')
    model = scripted(call, {"content": "done"})
    assert loop.run("alert", model, approve=lambda cmd: asked.append(cmd) or False) == "done"
    assert asked == ["rollout_undo(service='checkout')"]
    assert model.seen[1][-1]["content"] == "Action denied by user"
