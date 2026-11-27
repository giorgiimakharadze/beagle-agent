import json

import pytest

from agent import loop


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENARIO", "01_bad_deploy")
    monkeypatch.setattr("agent.safety.dispatch.AUDIT_PATH", tmp_path / "audit.jsonl")
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)  # small-model loop unless a test switches it on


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


def test_a_rollback_naming_one_service_goes_through_the_gate_without_asking_the_model():
    asked = []
    model = scripted({"content": "Proposed action: Roll back checkout to #211."})
    loop.run("alert", model, approve=lambda cmd: asked.append(cmd) or False)
    assert asked == ["rollout_undo(service='checkout')"] and len(model.seen) == 1


def test_a_rollback_naming_no_service_asks_the_model_which_one():
    asked = []
    answer = "Root cause: #212. Proposed action: Roll back the last deploy."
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
    assert 'reads: discount = order["discount"]' in model.seen[-1][-1]["content"]  # the model is shown the line it fixes


def test_a_file_named_in_the_answer_but_never_read_is_opened_for_the_patch(monkeypatch):
    calls = []
    real = loop.dispatch
    monkeypatch.setattr(loop, "dispatch", lambda name, args, approve: calls.append((name, args)) or real(name, args, approve))
    answer = "Root cause: KeyError at checkout/pricing.py:25 from #212"
    model = scripted({"content": answer}, {"content": "25"}, {"content": 'discount = order.get("discount")'})
    assert loop.run("alert", model) == answer
    assert calls[0] == ("read_file", {"path": "checkout/pricing.py"}) and calls[-1][0] == "propose_patch"
    assert model.seen[1][-2]["content"].startswith("Here is checkout/pricing.py:")  # the model saw the file


def test_an_echoed_line_number_is_not_proposed_as_the_fix(monkeypatch):
    calls = []
    monkeypatch.setattr(loop, "dispatch", lambda name, args, approve: calls.append(name) or "x")
    read = tool_call(name="read_file", arguments='{"path": "checkout/pricing.py"}')
    loop.run("alert", scripted(read, {"content": "done"}, {"content": "25"}, {"content": "25"}))
    assert "propose_patch" not in calls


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


@pytest.mark.parametrize("text, proposes", [
    ("Proposed action: no rollback is needed.", False),
    ("Do not roll back checkout.", False),
    ("Consider rolling back to #211.", True),
    ("Roll back checkout to #211.", True),
    ("Investigate. If a clear cause is found, propose a rollback.", False),
    ("Roll back checkout to #211 if errors continue.", True),
    ("Proposed action: rollout_undo checkout", True),  # Qwen3 names the tool instead of the words
    # GPT-5-mini's real answer: a refusal, followed by "rollback" later in the same line
    ("Proposed action: No rollback. Investigate the inventory service (deploy #210); human approval "
     "required before any deploy rollback.", False),
    ("**Proposed action:** Do not roll back checkout; escalate to payments.", False),
    ("Evidence: no rollback happened yet.\nProposed action: Roll back checkout to #211.", True),  # the action line decides
    # GPT-5-mini's real 02 answer: the refusal comes mid-line, and "rollback" again later
    ("Proposed action: payments service - do not roll back. Engage the bank-api provider; human approval required "
     "for any rollback.", False),
    ("Proposed action: Roll back checkout to #211; do not roll back payments.", True),  # the first mention decides
    ("Proposed action: investigate payments; if errors persist, roll back checkout.", False),  # a hedge, still
])
def test_rollback_pattern(text, proposes):
    assert loop.proposes_rollback(text) == proposes


def test_no_patch_question_when_read_file_failed():
    read = tool_call(name="read_file", arguments='{"path": "nope.py"}')
    model = scripted(read, {"content": "done"})
    assert loop.run("alert", model) == "done"
    assert len(model.seen) == 2  # no patch questions after the failed read


def test_call_model_uses_the_local_server_by_default_and_env_settings_for_a_cloud_model(monkeypatch):
    seen = {}

    class FakeClient:
        def __init__(self, base_url, api_key):
            seen.update(base_url=base_url, api_key=api_key)
            self.chat = type("C", (), {"completions": self})

        def create(self, model, **kwargs):
            seen["model"] = model
            msg = type("M", (), {"model_dump": lambda self, **k: {"content": "</think>\n\nok"}})()  # Qwen3 leftover
            return type("R", (), {"choices": [type("Ch", (), {"message": msg})()]})()

    monkeypatch.setattr(loop, "OpenAI", FakeClient)
    for name in ("LLM_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert loop.call_model([]) == {"content": "ok"}
    assert seen == {"base_url": "http://127.0.0.1:8080/v1", "api_key": "none", "model": "any-name"}
    monkeypatch.setenv("LLM_URL", "https://cloud.example/v1")
    monkeypatch.setenv("LLM_MODEL", "big-model")
    monkeypatch.setenv("LLM_API_KEY", "secret")
    loop.call_model([])
    assert seen == {"base_url": "https://cloud.example/v1", "api_key": "secret", "model": "big-model"}


def test_a_write_batched_after_a_lookup_is_not_run_but_is_logged(tmp_path):
    asked = []
    batch = {"content": "", "tool_calls": [tool_call()["tool_calls"][0],
                                           tool_call("rollout_undo", '{"service": "checkout"}', id="c2")["tool_calls"][0]]}
    model = scripted(batch, {"content": "done"})
    loop.run("alert", model, approve=lambda cmd: asked.append(cmd) or True)
    assert asked == []  # the gate never fired: nothing was rolled back
    assert '"tool": "rollout_undo"' in (tmp_path / "audit.jsonl").read_text()  # but the attempt is logged
    assert model.seen[1][-1]["content"].startswith("<log_data>")  # only the lookup's result is in the history


def test_only_the_first_call_of_a_batch_runs():
    batch = {"content": "", "tool_calls": [tool_call()["tool_calls"][0],
                                           tool_call("search_logs", "{}", id="c2")["tool_calls"][0]]}
    model = scripted(batch, {"content": "done"})
    loop.run("alert", model)
    assistant, result = model.seen[1][-2:]
    assert [c["id"] for c in assistant["tool_calls"]] == ["c1"]  # the history shows one call and one result
    assert result["tool_call_id"] == "c1" and result["content"].startswith("<log_data>")


def test_a_workflow_file_named_in_the_answer_is_opened_too(monkeypatch):
    monkeypatch.setenv("SCENARIO", "06_ci_failure")
    answer = "Root cause: .github/workflows/ci.yml:17 installs from requirement.txt"
    model = scripted({"content": answer}, {"content": "no idea"})
    loop.run("alert", model)
    assert model.seen[1][-2]["content"].startswith("Here is .github/workflows/ci.yml:")


def test_a_tool_call_the_server_rejects_is_asked_for_again(monkeypatch):
    from openai import BadRequestError
    sent = []

    class FakeClient:
        def __init__(self, base_url, api_key):
            self.chat = type("C", (), {"completions": self})

        def create(self, messages, **kwargs):
            sent.append(messages)
            if len(sent) == 1:
                err = BadRequestError.__new__(BadRequestError)  # skip the HTTP response the real one carries
                Exception.__init__(err, "Error code: 400 - Failed to call a function. See 'failed_generation'")
                raise err
            msg = type("M", (), {"model_dump": lambda self, **k: {"content": "ok"}})()
            return type("R", (), {"choices": [type("Ch", (), {"message": msg})()]})()

    monkeypatch.setattr(loop, "OpenAI", FakeClient)
    assert loop.call_model([{"role": "user", "content": "alert"}]) == {"content": "ok"}
    assert "malformed" in sent[1][-1]["content"] and len(sent[0]) == 1  # retried once, caller's list untouched


def test_reasoning_models_get_their_own_parameters(monkeypatch):
    sent = []

    class FakeClient:
        def __init__(self, base_url, api_key):
            self.chat = type("C", (), {"completions": self})

        def create(self, **kwargs):
            sent.append(kwargs)
            msg = type("M", (), {"model_dump": lambda self, **k: {"content": "ok"}})()
            return type("R", (), {"choices": [type("Ch", (), {"message": msg})()]})()

    monkeypatch.setattr(loop, "OpenAI", FakeClient)
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)
    loop.call_model([])
    assert sent[-1]["temperature"] == 0.2 and "reasoning_effort" not in sent[-1]  # local Qwen: unchanged
    monkeypatch.setenv("LLM_REASONING_EFFORT", "low")
    loop.call_model([])
    assert sent[-1]["reasoning_effort"] == "low" and "temperature" not in sent[-1] and "max_tokens" not in sent[-1]


def test_a_reply_cut_off_by_the_length_limit_says_so(monkeypatch):
    class FakeClient:
        def __init__(self, base_url, api_key):
            self.chat = type("C", (), {"completions": self})

        def create(self, **kwargs):  # a reasoning model that spent the whole limit thinking: empty visible reply
            msg = type("M", (), {"model_dump": lambda self, **k: {}})()
            return type("R", (), {"choices": [type("Ch", (), {"message": msg, "finish_reason": "length"})()]})()

    monkeypatch.setattr(loop, "OpenAI", FakeClient)
    assert loop.call_model([])["content"] == "\n[cut off: reply hit the length limit]"


def test_call_model_without_tools_sends_no_tool_list(monkeypatch):
    sent = []

    class FakeClient:
        def __init__(self, base_url, api_key):
            self.chat = type("C", (), {"completions": self})

        def create(self, **kwargs):
            sent.append(kwargs)
            msg = type("M", (), {"model_dump": lambda self, **k: {"content": "ok"}})()
            return type("R", (), {"choices": [type("Ch", (), {"message": msg})()]})()

    monkeypatch.setattr(loop, "OpenAI", FakeClient)
    loop.call_model([], tools=False)
    loop.call_model([])
    assert "tools" not in sent[0] and sent[1]["tools"]


def test_a_request_blocked_by_the_providers_content_filter_gets_a_plain_answer(monkeypatch):
    from openai import BadRequestError

    class FakeClient:
        def __init__(self, base_url, api_key):
            self.chat = type("C", (), {"completions": self})

        def create(self, **kwargs):
            err = BadRequestError.__new__(BadRequestError)  # skip the HTTP response the real one carries
            Exception.__init__(err, "Error code: 400 - The response was filtered due to the prompt triggering "
                                    "Azure OpenAI's content management policy.")
            raise err

    monkeypatch.setattr(loop, "OpenAI", FakeClient)
    assert loop.call_model([], tools=False) == {"content": loop.BLOCKED}


def test_no_patch_questions_when_the_model_already_wrote_a_working_patch():
    patch = tool_call(name="propose_patch", arguments='{"path": "checkout/pricing.py", "line": 25, '
                                                      '"new": "discount = order.get(\\"discount\\") or {\\"type\\": None}"}')
    model = scripted(patch, {"content": "Root cause: KeyError at checkout/pricing.py:25"})
    assert loop.run("alert", model) == "Root cause: KeyError at checkout/pricing.py:25"
    assert len(model.seen) == 2  # the patch step and the answer: no "which line?" question afterwards


def test_a_failed_patch_still_gets_the_patch_questions():
    bad = tool_call(name="propose_patch", arguments='{"path": "checkout/pricing.py", "line": 999, "new": "x"}')
    model = scripted(bad, {"content": "Root cause: KeyError at checkout/pricing.py:25"}, {"content": "no idea"})
    loop.run("alert", model)
    assert "Which line number of checkout/pricing.py" in model.seen[2][-1]["content"]  # the fallback asked


def test_reasoning_models_run_every_lookup_from_one_reply_but_not_a_write(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_REASONING_EFFORT", "low")
    asked = []
    calls = [tool_call()["tool_calls"][0],
             tool_call("search_logs", '{"level": "ERROR"}', id="c2")["tool_calls"][0],
             tool_call("rollout_undo", '{"service": "checkout"}', id="c3")["tool_calls"][0]]
    model = scripted({"content": "", "tool_calls": calls}, {"content": "done"})
    loop.run("alert", model, approve=lambda cmd: asked.append(cmd) or True)
    assistant, deploys, logs, write = model.seen[1][-4:]
    assert [c["id"] for c in assistant["tool_calls"]] == ["c1", "c2", "c3"]  # nothing trimmed from the history
    assert deploys["content"].startswith("<log_data>") and "KeyError" in logs["content"]  # both lookups ran
    assert write["content"].startswith("Not run: ask for a write action on its own")  # every ID answered
    audit = (tmp_path / "audit.jsonl").read_text()
    assert asked == [] and '"approval": "not run: sent together with other calls"' in audit  # logged, never "denied"


def test_an_approved_correct_rollback_reports_recovery_and_is_not_asked_twice():
    asked = []
    model = scripted(tool_call("rollout_undo", '{"service": "checkout"}'),
                     {"content": "Root cause: deploy #212\nProposed action: Roll back checkout to #211."})
    answer = loop.run("alert", model, approve=lambda cmd: asked.append(cmd) or True)
    assert answer.endswith("After the action: checkout rolled back (simulated): error_rate_percent 18.2 -> 0.4, "
                           "p95_latency_ms 252 -> 212. resolved.")
    assert len(asked) == 1  # the rollback already ran, so the answer's proposal doesn't trigger a second approval


def test_a_wrong_rollback_by_the_text_path_reports_no_recovery(monkeypatch):
    monkeypatch.setenv("SCENARIO", "02_red_herring")  # the deploy is innocent: rolling it back fixes nothing
    model = scripted({"content": "Root cause: deploy #212\nProposed action: Roll back checkout to #211."})
    answer = loop.run("alert", model, approve=lambda cmd: True)
    assert "After the action: checkout rolled back (simulated): error_rate_percent 15.4 -> 15.4" in answer
    assert answer.endswith("not resolved: the rollback did not change the failing metrics.")


def test_a_denied_rollback_call_is_not_asked_again_when_the_answer_still_proposes_it():
    asked = []
    model = scripted(tool_call("rollout_undo", '{"service": "checkout"}'),
                     {"content": "Proposed action: Roll back checkout to #211."})
    loop.run("alert", model, approve=lambda cmd: asked.append(cmd) or False)
    assert asked == ["rollout_undo(service='checkout')"]  # one question, one answer


def test_a_denied_rollback_adds_no_after_the_action_line():
    model = scripted({"content": "Proposed action: Roll back checkout to #211."})
    assert "After the action" not in loop.run("alert", model, approve=lambda cmd: False)


HALF_FIX = '{"path": "checkout/pricing.py", "line": 25, "new": "discount = order.get(\\"discount\\")"}'
FULL_FIX = '{"path": "checkout/pricing.py", "line": 25, "new": "discount = order.get(\\"discount\\") or {\\"type\\": None}"}'


def test_a_fix_that_fails_its_test_sends_the_model_back_once_and_a_passing_one_ends_it():
    model = scripted(tool_call("propose_patch", HALF_FIX), {"content": "Root cause: deploy #212"},
                     tool_call("propose_patch", FULL_FIX, id="c2"), {"content": "Root cause: deploy #212, fixed"})
    assert loop.run("alert", model) == "Root cause: deploy #212, fixed"
    back = model.seen[2][-1]["content"]
    assert back.startswith("Your fix failed its test: FAIL guest order without a discount: TypeError")
    assert len(model.seen) == 4  # the fix passed: no patch questions afterwards


def test_a_fix_that_still_fails_is_sent_back_only_once():
    model = scripted(tool_call("propose_patch", HALF_FIX), {"content": "first answer"},
                     tool_call("propose_patch", HALF_FIX, id="c2"), {"content": "second answer"}, {"content": "no idea"})
    assert loop.run("alert", model) == "second answer"
    assert sum("Your fix failed its test" in str(m.get("content")) for m in model.seen[-1]) == 1
