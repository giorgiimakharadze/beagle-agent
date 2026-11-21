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


def test_a_proposed_rollback_goes_through_the_gate_with_the_service_the_model_names():
    asked = []
    answer = "Root cause: #212. Proposed action: Roll back checkout to #211."
    model = scripted({"content": answer}, {"content": "checkout"})
    assert loop.run("alert", model, approve=lambda cmd: asked.append(cmd) or False) == answer
    assert asked == ["rollout_undo(service='checkout')"]
    assert "one word" in model.seen[1][-1]["content"]


def test_no_gate_call_when_the_service_reply_is_not_a_known_service():
    answer = "Proposed action: Roll back the last deploy."
    model = scripted({"content": answer}, {"content": "I am not sure"})
    loop.run("alert", model, approve=lambda cmd: pytest.fail("gate must not be asked"))


def test_no_forced_call_when_the_answer_does_not_propose_a_rollback():
    model = scripted({"content": "Root cause: payments. Proposed action: Do not roll back checkout. Escalate."})
    loop.run("alert", model, approve=lambda cmd: pytest.fail("gate must not be asked"))
    assert len(model.seen) == 1


def test_after_reading_a_file_the_loop_asks_for_the_line_and_proposes_the_patch(monkeypatch):
    calls = []
    real = loop.dispatch
    monkeypatch.setattr(loop, "dispatch", lambda name, args, approve: calls.append((name, args)) or real(name, args, approve))
    read = tool_call(name="read_file", arguments='{"path": "checkout/pricing.py"}')
    model = scripted(read, {"content": "Root cause: #212"}, {"content": "Line 25."}, {"content": '`25:     discount = order.get("discount")`'})
    assert loop.run("alert", model) == "Root cause: #212"
    assert calls[-1] == ("propose_patch", {"path": "checkout/pricing.py", "line": 25, "new": '    discount = order.get("discount")'})


def test_no_patch_question_when_no_file_was_read_or_no_line_number_comes_back():
    model = scripted({"content": "Root cause: payments"})
    loop.run("alert", model)
    assert len(model.seen) == 1
    read = tool_call(name="read_file", arguments='{"path": "checkout/pricing.py"}')
    model = scripted(read, {"content": "done"}, {"content": "no idea"})
    assert loop.run("alert", model) == "done"
    assert len(model.seen) == 3  # no third question


def test_brackets_in_tool_output_are_shown_and_do_not_crash_the_printer(monkeypatch):
    monkeypatch.setattr(loop, "dispatch", lambda name, args, approve: "ERROR [status=500, stack=pricing.py:25] [/oops]")
    model = scripted(tool_call(), {"content": "done [/x]"})
    with loop.console.capture() as shown:
        assert loop.run("alert", model) == "done [/x]"
    assert "[status=500, stack=pricing.py:25] [/oops]" in shown.get()


def test_a_failing_follow_up_does_not_lose_the_final_answer():
    replies = iter([{"content": "Proposed action: Roll back checkout."}])

    def model(messages):
        try:
            return next(replies)
        except StopIteration:
            raise RuntimeError("context overflow")
    assert loop.run("alert", model) == "Proposed action: Roll back checkout."
