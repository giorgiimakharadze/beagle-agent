"""The web page's run logic: per-session scenario, live steps, approvals from a button."""
import threading
from types import SimpleNamespace

import pytest

gr = pytest.importorskip("gradio")
import openai  # noqa: E402
import app  # noqa: E402
from agent import config, loop  # noqa: E402
from agent.report import format_result  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr("agent.safety.dispatch.AUDIT_PATH", tmp_path / "audit.jsonl")


def scripted_model(*replies):
    it = iter(replies)
    return lambda messages: next(it)


def call(name, arguments):
    return {"content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": name, "arguments": arguments}}]}


def test_a_run_shows_the_alert_each_tool_call_and_the_answer(monkeypatch):
    monkeypatch.setattr(loop, "call_model", scripted_model(call("get_recent_deploys", "{}"), {"content": "Root cause: payments"}))
    chat, status, _, _ = list(app.investigate("05_slow_dependency", SimpleNamespace(session_hash="s1")))[-1]
    assert "p95 latency" in chat[0]["content"]  # 05's alert, not the env var's scenario
    assert chat[1]["metadata"]["title"] == "Step 1 · Checked recent deploys" and "Restyle checkout button" in chat[1]["content"]
    assert chat[-1]["content"] == "### Result\n**What went wrong:** Payments"  # marked as the result, friendly names
    assert status.startswith("**Done** in 1 step.")


def test_a_rollback_waits_for_the_button(monkeypatch):
    monkeypatch.setattr(loop, "call_model", scripted_model(call("rollout_undo", '{"service": "checkout"}'), {"content": "done"}))
    steps = app.investigate("01_bad_deploy", SimpleNamespace(session_hash="s2"))
    next(steps)  # the alert
    chat, status, panel, text = next(steps)  # the approval question: the panel appears, in plain words
    assert panel["visible"] and "roll back **checkout**" in text and status.startswith("**Waiting for you")
    threading.Timer(0.1, app.decide, (False, SimpleNamespace(session_hash="s2"))).start()
    chat, status, panel, text = list(steps)[-1]
    assert any(m["content"] == "You denied the action." for m in chat) and not panel["visible"]


def test_a_model_that_cannot_be_reached_gets_a_plain_message(monkeypatch):
    def down(messages):
        raise openai.APIConnectionError(request=None)
    monkeypatch.setattr(loop, "call_model", down)
    chat, status, _, _ = list(app.investigate("01_bad_deploy", SimpleNamespace(session_hash="s4")))[-1]
    assert "Can't reach the model" in chat[-1]["content"] and status.startswith("**Stopped")


def test_a_scenario_name_from_the_browser_cannot_leave_the_scenarios_folder():
    with pytest.raises(gr.Error):
        next(app.investigate("../../agent", SimpleNamespace(session_hash="s3")))


def test_the_per_thread_scenario_wins_over_the_env_var(monkeypatch):
    monkeypatch.setenv("SCENARIO", "01_bad_deploy")
    seen = []
    def work():
        config.CURRENT_SCENARIO.set("06_ci_failure")
        seen.append(config.scenario_name())
    t = threading.Thread(target=work)
    t.start(); t.join()
    assert seen == ["06_ci_failure"] and config.scenario_name() == "01_bad_deploy"  # other threads unaffected


def test_the_result_reads_cause_and_action_first_with_friendly_names():
    six = ("Deploy match: yes\nOne clear cause: yes\nRoot cause: deploy #212 broke apply_discount\n"
           "Evidence: KeyError at pricing.py:25\nConfidence: high\nProposed action: roll back checkout to #211")
    lines = format_result("Let me summarise.\n" + six).split("\n\n")
    assert lines[0] == "### Result\n**What went wrong:** Deploy #212 broke apply_discount"
    assert lines[1] == "**Recommended action:** Roll back checkout to #211"
    assert "**Caused by a recent deploy?** Yes" in lines and lines[-1] == "---\nLet me summarise."
    assert format_result("no idea") == "### Result\nno idea"  # not the six-line format: shown as it came


def test_a_cloud_key_without_a_password_refuses_to_start(monkeypatch):
    launched = []
    monkeypatch.setattr(app.demo, "launch", lambda **kw: launched.append(kw))
    monkeypatch.setattr(loop.console, "quiet", loop.console.quiet)  # main() mutes it; put it back afterwards
    monkeypatch.setenv("LLM_API_KEY", "a-real-key")
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    with pytest.raises(SystemExit, match="APP_PASSWORD is not set"):
        app.main()
    assert launched == []  # never served without a login
    monkeypatch.setenv("APP_PASSWORD", "amber-kettle-42")
    app.main()
    assert launched[0]["auth"] == ("reviewer", "amber-kettle-42")
    monkeypatch.delenv("LLM_API_KEY")
    monkeypatch.delenv("APP_PASSWORD")
    app.main()  # local model, no key: an open page is fine
    assert launched[1]["auth"] is None


def test_the_result_shows_what_the_action_did():
    shown = format_result("Root cause: #212\nProposed action: roll back checkout\nAfter the action: checkout rolled back "
                          "(simulated): error_rate_percent 18.2 -> 0.4. resolved.")
    assert "**After the action:** Checkout rolled back (simulated): error_rate_percent 18.2 -> 0.4. resolved." in shown


def test_on_linux_the_web_app_hides_its_environment_from_tested_fixes(monkeypatch):
    calls = []
    monkeypatch.setattr(app.demo, "launch", lambda **kw: None)
    monkeypatch.setattr(loop.console, "quiet", loop.console.quiet)
    monkeypatch.setattr(app.sys, "platform", "linux")
    libc = type("Libc", (), {"prctl": staticmethod(lambda *a: calls.append(a))})()
    monkeypatch.setattr(app.ctypes, "CDLL", lambda name: libc)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    app.main()
    assert calls == [(4, 0, 0, 0, 0)]  # PR_SET_DUMPABLE off


def test_charts_show_every_service_and_a_deploy_as_a_vertical_line():
    frame = app.metric_chart("02_red_herring", "error_rate_percent")
    assert {"checkout", "payments", "inventory"} <= set(frame["series"])  # payments rising is the real clue in 02
    deploy = frame[frame["series"] == "deploy #212 (checkout)"]
    assert len(deploy) == 2 and deploy["time"].nunique() == 1  # two points at one minute: a vertical line
    assert list(deploy["value"]) == [0, frame["value"].max()]  # from the bottom to the top of the chart


def test_charts_skip_deploys_outside_the_window_and_unknown_scenarios():
    assert not app.metric_chart("03_ambiguous", "p95_latency_ms")["series"].str.startswith("deploy").any()
    assert app.metric_chart("../../agent", "p95_latency_ms").empty  # the name comes from the browser

