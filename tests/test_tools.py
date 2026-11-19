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
    assert set(TOOLS) == {"search_logs", "get_recent_deploys", "rollout_undo"}
    assert [n for n, t in TOOLS.items() if t["write"]] == ["rollout_undo"]
    assert "Rolled back checkout" in TOOLS["rollout_undo"]["func"]("checkout")
    names = [s["function"]["name"] for s in tool_schemas()]
    assert names == list(TOOLS)
