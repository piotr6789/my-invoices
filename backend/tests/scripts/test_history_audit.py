"""scripts/history_audit.py finds data that was committed once and deleted later."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(SCRIPTS))
load("privacy_check")
audit = load("history_audit")


def run(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)  # noqa: S603, S607


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    run(tmp_path, "init", "-q")
    run(tmp_path, "config", "user.name", "Tester")
    run(tmp_path, "config", "user.email", "tester@users.noreply.github.com")
    return tmp_path


def commit(repo: Path, name: str, content: str, message: str = "Add file") -> None:
    (repo / name).write_text(content, encoding="utf-8")
    run(repo, "add", "-A")
    run(repo, "commit", "-q", "-m", message)


def test_a_clean_history_passes(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    commit(repo, "a.txt", "hello\n")
    monkeypatch.chdir(repo)
    assert audit.main([]) == 0


def test_data_deleted_in_a_later_commit_is_still_found(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "NIP " + "1" * 10  # assembled so this file does not trip the privacy check
    commit(repo, "notes.txt", secret + "\n")
    commit(repo, "notes.txt", "clean\n", "Remove it")
    monkeypatch.chdir(repo)
    assert audit.main([]) == 1
    err = capsys.readouterr().err
    assert "notes.txt" in err
    assert "1" * 10 not in err  # findings never echo the matched text


def test_a_real_author_email_is_a_warning_and_fails_only_when_strict(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run(repo, "config", "user.email", "someone@" + "gmail.com")
    commit(repo, "a.txt", "hello\n")
    monkeypatch.chdir(repo)
    assert audit.main([]) == 0
    assert "noreply" in capsys.readouterr().err
    assert audit.main(["--strict"]) == 1


def test_a_co_author_trailer_is_reported(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    commit(repo, "a.txt", "hello\n", "Add file\n\nCo-Authored-By: Bot <bot@example.com>")
    monkeypatch.chdir(repo)
    assert audit.main([]) == 1
