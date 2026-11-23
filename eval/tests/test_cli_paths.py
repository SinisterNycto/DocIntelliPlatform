from pathlib import Path

from harness import __main__ as cli


def test_state_file_defaults_next_to_the_eval_dir(monkeypatch):
    monkeypatch.delenv("EVAL_STATE_FILE", raising=False)

    assert cli.state_path() == cli.EVAL_DIR / ".state.json"


def test_state_file_can_be_relative_to_the_eval_dir_or_absolute(monkeypatch):
    monkeypatch.setenv("EVAL_STATE_FILE", ".state-p4.json")
    assert cli.state_path() == cli.EVAL_DIR / ".state-p4.json"

    monkeypatch.setenv("EVAL_STATE_FILE", "/somewhere/else.json")
    assert cli.state_path() == Path("/somewhere/else.json")


def test_project_suffix_defaults_to_nothing(monkeypatch):
    monkeypatch.delenv("EVAL_PROJECT_SUFFIX", raising=False)
    assert cli.project_suffix() == ""

    monkeypatch.setenv("EVAL_PROJECT_SUFFIX", "-p4")
    assert cli.project_suffix() == "-p4"
