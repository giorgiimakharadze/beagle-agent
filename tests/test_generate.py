"""Writing new files: extraction, checking with one retry, and asking before saving."""
import shutil

import pytest

from agent import cli, generate as gen

GOOD_TF = 'resource "azurerm_resource_group" "rg" {\n  name     = "rg-demo"\n  location = "westeurope"\n}\n'
BAD_TF = 'resource "azurerm_resource_group" "rg" {\n  name = "rg-demo"\n'  # missing closing brace


def replies(*texts):
    it, seen = iter(texts), []

    def model(messages):
        seen.append(list(messages))
        return {"content": next(it)}
    model.seen = seen
    return model


def test_the_file_is_taken_from_the_code_block_and_the_rest_is_the_note():
    code, notes = gen._split("Here you go:\n```yaml\nname: ci\n```\nRuns pytest on push.")
    assert code == "name: ci\n" and notes == "Here you go:\n\nRuns pytest on push."


def test_no_code_block_means_no_file():
    result = gen.generate("a workflow running pytest", "ci.yml", model=replies("Sorry, I can't."))
    assert result.code == "" and "wrote no file" in result.check


def test_a_failed_check_gets_one_retry_with_the_checkers_words(monkeypatch):
    checks = iter([(False, "terraform reported: Unclosed configuration block"), (True, "Checked with terraform: no problems found.")])
    monkeypatch.setattr(gen, "validate", lambda name, code: next(checks))
    model = replies(f"```hcl\n{BAD_TF}```", f"```hcl\n{GOOD_TF}```")
    result = gen.generate("a resource group", "main.tf", model=model)
    assert "Unclosed configuration block" in model.seen[1][-1]["content"]  # the model saw the checker's report
    assert result.code == GOOD_TF and result.check.startswith("Fixed after one retry.")


def test_file_types_without_an_installed_checker_say_so(monkeypatch):
    monkeypatch.setattr(gen.shutil, "which", lambda tool: None)
    assert gen.validate(".github/workflows/ci.yml", "name: ci") == (None, "Not checked: actionlint is not installed.")
    assert gen.validate("notes.txt", "hello")[1] == "Not checked: no checker for this file type."


@pytest.mark.skipif(not shutil.which("terraform"), reason="terraform not installed")
def test_terraform_syntax_is_really_checked():
    assert gen.validate("main.tf", GOOD_TF)[0] is True
    passed, report = gen.validate("main.tf", BAD_TF)
    assert passed is False and report.startswith("terraform reported:") and "main.tf" in report


def test_the_terminal_asks_before_saving_and_warns_before_overwriting(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "generate", lambda request, name, existing: gen.Generated("name: ci\n", "", "Not checked."))
    target = tmp_path / ".github" / "workflows" / "ci.yml"
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    cli.main(["generate", "a workflow", "--out", str(target)])
    assert not target.exists() and "Not saved." in capsys.readouterr().out
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or "y")
    cli.main(["generate", "a workflow", "--out", str(target)])
    assert target.read_text() == "name: ci\n" and "Save to" in asked[0]
    cli.main(["generate", "a workflow", "--out", str(target)])
    assert "exists. Overwrite it?" in asked[1]


def test_the_web_tab_shows_the_file_to_copy(monkeypatch):
    app = pytest.importorskip("app")
    monkeypatch.setattr(app, "generate", lambda request, name: gen.Generated("name: ci\n", "Runs pytest.", "Not checked."))
    status, code = app.write_file("a workflow", ".github/workflows/ci.yml")
    assert code["value"] == "name: ci\n" and code["language"] == "yaml" and code["visible"]
    assert status.startswith("**Not checked.**") and "Runs pytest." in status


def test_a_request_without_a_real_description_is_refused_not_guessed():
    for request in ("", "…", "ci yml"):
        result = gen.generate(request, "ci.yml", model=lambda m: 1 / 0)  # the model must not even be asked
        assert result.code == "" and result.check.startswith("Describe the file you need")


def test_the_terminal_says_why_no_file_was_written(monkeypatch):
    from agent import loop
    monkeypatch.setattr(cli, "generate", lambda request, name, existing: gen.Generated(
        "", loop.BLOCKED, "The model wrote no file. Try describing it again."))
    with pytest.raises(SystemExit, match="safety filter blocked"):
        cli.main(["generate", "a workflow running pytest"])
