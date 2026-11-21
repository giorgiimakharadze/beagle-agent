import pytest

from agent import data
from agent.safety.dispatch import dispatch
from agent.tools.source import propose_patch, read_file


@pytest.fixture(autouse=True)
def default_scenario(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENARIO", "01_bad_deploy")
    monkeypatch.setattr("agent.safety.dispatch.AUDIT_PATH", tmp_path / "audit.jsonl")


# ---------------------------------------------------------------- path safety
@pytest.mark.parametrize("bad", [
    "../logs.jsonl",
    "checkout/../../logs.jsonl",
    "../../../keys/01_bad_deploy.json",
    r"..\..\keys\01_bad_deploy.json",
    "C:/Windows/win.ini",
    "/etc/passwd",
])
def test_paths_outside_source_are_refused(bad):
    with pytest.raises((ValueError, FileNotFoundError)):
        data.source_path(bad)


def test_the_answer_key_cannot_be_reached_through_read_file():
    out = dispatch("read_file", {"path": "../../../keys/01_bad_deploy.json"})
    assert out.startswith("Error:") and "root_cause" not in out


def test_scenario_without_source_says_so(monkeypatch):
    monkeypatch.setenv("SCENARIO", "02_red_herring")
    with pytest.raises(FileNotFoundError, match="no source code"):
        read_file("checkout/pricing.py")


# ---------------------------------------------------------------- the tools
def test_read_file_shows_numbered_lines_with_the_buggy_one():
    out = read_file("checkout/pricing.py")
    assert 'discount = order["discount"]' in next(l for l in out.splitlines() if l.startswith("25: "))


def test_propose_patch_returns_a_diff_keeps_indentation_and_writes_nothing():
    path = data.source_path("checkout/pricing.py")
    before = path.read_text(encoding="utf-8")
    diff = propose_patch("checkout/pricing.py", 25, 'discount = order.get("discount")')  # sent without indentation
    assert '-    discount = order["discount"]' in diff and '+    discount = order.get("discount")' in diff
    assert path.read_text(encoding="utf-8") == before


def test_propose_patch_rejects_a_bad_line_and_no_ops():
    assert propose_patch("checkout/pricing.py", 0, "x").startswith("Error:")
    assert propose_patch("checkout/pricing.py", 9999, "x").startswith("Error:")
    same = 'discount = order["discount"]'
    assert propose_patch("checkout/pricing.py", 25, same).startswith("No change")
