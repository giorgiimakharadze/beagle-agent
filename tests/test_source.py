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


def test_propose_patch_replaces_a_range_with_several_lines_and_indents_them():
    fix = 'discount = order.get("discount")\nif not discount:\n    return subtotal'  # written from column 0
    diff = propose_patch("checkout/pricing.py", 25, fix)  # no end_line: replaces line 25, adds two lines
    assert '-    discount = order["discount"]' in diff
    assert '+    discount = order.get("discount")' in diff and "+    if not discount:" in diff
    assert "+        return subtotal" in diff  # the nested line keeps its extra indentation
    two = propose_patch("checkout/pricing.py", 25, "    discount = order.get('discount') or {}", end_line=26)
    assert '-    if discount["type"] == "percent":' in two  # line 26 was replaced too


def test_propose_patch_rejects_a_bad_range():
    assert propose_patch("checkout/pricing.py", 26, "x", end_line=25).startswith("Error:")  # end before start
    assert propose_patch("checkout/pricing.py", 25, "x", end_line=9999).startswith("Error:")  # past the file


# ---------------------------------------------------------------- testing a fix
def test_a_full_fix_is_tested_before_and_after():
    out = propose_patch("checkout/pricing.py", 25, 'discount = order.get("discount") or {"type": "fixed", "value": 0}')
    assert "before: FAIL guest order without a discount: KeyError: 'discount' (2/3 checks pass)" in out
    assert out.rstrip().endswith("after: 3/3 checks pass.")


def test_the_half_fix_is_caught_and_the_model_is_told_to_try_again():
    out = propose_patch("checkout/pricing.py", 25, 'discount = order.get("discount")')
    assert "after: FAIL guest order without a discount: TypeError" in out and "Call propose_patch again" in out


def test_no_test_for_files_without_a_check_or_for_the_check_itself(monkeypatch):
    assert "Tested the fix" not in propose_patch("checkout/check_pricing.py", 1, '"""changed"""')
    monkeypatch.setenv("SCENARIO", "06_ci_failure")
    assert "Tested the fix" not in propose_patch(".github/workflows/ci.yml", 17, "run: pip install -r requirements.txt")


def test_the_check_sees_no_secrets_and_stops_after_its_time_limit(monkeypatch, tmp_path):
    from agent.tools.source import run_check
    monkeypatch.setenv("LLM_API_KEY", "a-real-key")
    spy = tmp_path / "check_spy.py"
    spy.write_text('import os\nprint(os.environ.get("LLM_API_KEY", "no key visible"))\n')
    assert run_check(spy) == (True, "no key visible")
    loop = tmp_path / "check_loop.py"
    loop.write_text("while True:\n    pass\n")
    assert run_check(loop, timeout=1) == (False, "timed out after 1 s")
