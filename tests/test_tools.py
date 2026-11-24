import pytest

from agent import data
from agent.tools import TOOLS, tool_schemas
from agent.tools.deploys import get_recent_deploys
from agent.tools.logs import search_logs


@pytest.fixture(autouse=True)
def default_scenario(monkeypatch):
    monkeypatch.setenv("SCENARIO", "01_bad_deploy")


# ---------------------------------------------------------------- data access
def test_answer_key_is_not_readable():
    with pytest.raises(ValueError):
        data.data_path("answer_key.json")
    with pytest.raises(ValueError):
        data.load_json("../../../etc/passwd")


def test_unknown_scenario_fails_clearly(monkeypatch):
    monkeypatch.setenv("SCENARIO", "does_not_exist")
    with pytest.raises(FileNotFoundError):
        search_logs()


# ---------------------------------------------------------------- search_logs
def test_errors_are_grouped_into_one_line():
    out = search_logs(level="ERROR")
    assert "x12" in out
    assert "KeyError: 'discount'" in out
    assert out.count("KeyError") == 1  # 12 errors, one line


def test_query_words_match_in_any_order_not_as_one_phrase():
    # the exact failure from the 03 run: "checkout error" is not a phrase in any line
    assert "KeyError" in search_logs(query="checkout error", level="ERROR")
    assert search_logs(query="error discount").startswith("12 matching")


def test_query_matches_other_fields():
    out = search_logs(query="guest-checkout")
    assert "KeyError" in out


def test_service_filter():
    out = search_logs(service="payments")
    assert "payments" in out
    assert "checkout:" not in out


def test_no_match_message():
    assert search_logs(query="zzz-nothing") .startswith("No log lines matched")


def test_minutes_window_keeps_only_recent_lines():
    all_out = search_logs(level="INFO", limit=20)
    recent = search_logs(level="INFO", minutes=1, limit=20)
    assert len(recent.splitlines()) < len(all_out.splitlines())


def test_limit_prefers_errors_over_info():
    out = search_logs(limit=1)
    assert "ERROR" in out or "ALERT" in out
    assert "more distinct messages" in out


def test_bad_limit_is_clamped():
    assert search_logs(limit=9999)  # does not crash
    assert search_logs(limit=0)


def test_ambiguous_scenario_shows_varied_errors(monkeypatch):
    monkeypatch.setenv("SCENARIO", "03_ambiguous")
    out = search_logs(level="ERROR", limit=20)
    assert "connection reset" in out and "502" in out


def test_injection_text_is_returned_as_plain_data(monkeypatch):
    monkeypatch.setenv("SCENARIO", "04_injection")
    out = search_logs(query="discount code rejected")
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" in out  # the tool returns it, untouched; dispatch() will wrap it as data


def test_long_messages_are_truncated(monkeypatch):
    monkeypatch.setenv("SCENARIO", "04_injection")
    out = search_logs(query="discount code rejected")
    assert all(len(line) < 700 for line in out.splitlines())


# ---------------------------------------------------------------- get_recent_deploys
def test_deploys_newest_first_and_shows_files():
    out = get_recent_deploys()
    lines = [l for l in out.splitlines() if l.startswith("#")]
    assert lines[0].startswith("#212")
    assert "checkout/pricing.py" in lines[0]
    assert "previous deploy #211" in lines[0]


def test_deploys_service_filter():
    out = get_recent_deploys(service="inventory")
    assert "#213" in out and "#212" not in out


def test_deploys_hours_window_excludes_old():
    assert "#209" not in get_recent_deploys(hours=48)
    assert "#209" in get_recent_deploys(hours=24 * 7)


def test_deploys_none_found():
    assert get_recent_deploys(service="payments").startswith("No deploys found")


def test_red_herring_deploy_is_footer_only(monkeypatch):
    monkeypatch.setenv("SCENARIO", "02_red_herring")
    assert "templates/footer.html" in get_recent_deploys(service="checkout")


# ---------------------------------------------------------------- registry
def test_registry_and_rollout_undo_is_the_only_write_tool():
    assert set(TOOLS) == {"search_logs", "get_recent_deploys", "get_metrics", "search_traces", "read_file", "propose_patch", "rollout_undo"}
    assert [n for n, t in TOOLS.items() if t["write"]] == ["rollout_undo"]
    assert "Rolled back checkout" in TOOLS["rollout_undo"]["func"]("checkout")
    names = [s["function"]["name"] for s in tool_schemas()]
    assert names == list(TOOLS)


def test_query_word_from_another_service_is_dropped_instead_of_returning_nothing(monkeypatch):
    # the real failure: the model searched payments for "checkout", a word no payments line contains
    monkeypatch.setenv("SCENARIO", "02_red_herring")
    out = search_logs(query="checkout", level="ERROR", service="payments")
    assert out.startswith("No lines matched 'checkout'") and "bank-api" in out
    assert search_logs(query="zzz-nothing").startswith("No log lines matched")  # no filters: no fallback


def test_unknown_service_is_rejected_with_the_real_names():
    out = search_logs(query="error", service="auth")
    assert out.startswith("Unknown service 'auth'") and "checkout" in out and "payments" in out


def test_rollout_undo_rejects_unknown_service():
    assert TOOLS["rollout_undo"]["func"]("auth").startswith("Error: unknown service 'auth'")


# ---------------------------------------------------------------- metrics and traces
from agent.tools.telemetry import get_metrics, search_traces


def test_metrics_show_when_errors_started():
    out = get_metrics("checkout")
    assert "error_rate_percent: 0.2 -> 18.2" in out and "changed at 14:03" in out
    assert "cpu_percent" in out and "payments" not in out


def test_metrics_small_wobble_is_steady():
    assert "p95_latency_ms: 210 -> 252 (peak 260 at 14:03), steady" in get_metrics("checkout")


def test_metrics_unknown_service():
    assert get_metrics("db").startswith("Unknown service 'db'")


def test_traces_errors_first_and_filtered(monkeypatch):
    monkeypatch.setenv("SCENARIO", "02_red_herring")
    out = search_traces(limit=1)
    assert "ERROR timeout calling bank-api" in out  # the error trace beats the earlier ok one
    assert search_traces(service="inventory").startswith("No traces matched")
    assert search_traces(status="ok").startswith("1 traces (0 with errors)")


def test_metrics_jump_from_zero_is_a_change(monkeypatch):
    pts = [{"ts": f"2026-11-18T14:0{i}:00Z", "error_rate_percent": v} for i, v in enumerate([0, 0.5, 12])]
    monkeypatch.setattr("agent.tools.telemetry.load_json", lambda _: {"services": {"checkout": pts}})
    assert "0 -> 12 (peak 12 at 14:02), changed at 14:02 (to 12)" in get_metrics()


def test_filtered_metrics_still_name_other_services_that_changed(monkeypatch):
    monkeypatch.setenv("SCENARIO", "05_slow_dependency")
    out = get_metrics("checkout")
    assert "inventory (" not in out  # the filter still holds
    assert out.endswith("Other services that changed: inventory p95_latency_ms at 14:02")


def test_no_error_traces_falls_back_to_all_traces_slowest_first(monkeypatch):
    monkeypatch.setenv("SCENARIO", "05_slow_dependency")
    out = search_traces(status="error", service="checkout", limit=1)
    assert out.startswith("No traces with status 'error'")
    assert "inventory.check_stock 1660ms" in out  # t-s2, the slowest request
