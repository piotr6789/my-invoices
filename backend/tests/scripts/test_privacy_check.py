"""Tests for scripts/privacy_check.py. Sensitive-looking samples are assembled at runtime so this
file itself never trips the check."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "privacy_check.py"


def load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("privacy_check", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["privacy_check"] = module  # dataclasses need the module registered
    spec.loader.exec_module(module)
    return module


pc = load_module()


def write(root: Path, rel: str, content: str = "x") -> str:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return rel


def rules(violations: list[object]) -> list[str]:
    return [v.rule for v in violations]  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "path",
    ["data/invoices.sqlite", "backups/x.tar.gz", "imports/a.txt", ".env", "x/.env.local", "a.db"],
)
def test_forbidden_paths_are_rejected(tmp_path: Path, path: str) -> None:
    assert pc.scan(tmp_path, [write(tmp_path, path)])


def test_local_denylist_file_can_never_be_committed(tmp_path: Path) -> None:
    write(tmp_path, ".privacy-denylist.local", "secretcorp")
    found = pc.scan(tmp_path, [".privacy-denylist.local"])
    assert rules(found) == ["forbidden path (local data, secrets or database)"]


def test_env_example_is_allowed(tmp_path: Path) -> None:
    assert pc.scan(tmp_path, [write(tmp_path, ".env.example", "A=1")]) == []


def test_spreadsheets_are_only_allowed_in_fixtures(tmp_path: Path) -> None:
    bad = write(tmp_path, "docs/export.csv", "a,b")
    good = write(tmp_path, "backend/tests/fixtures/xtb/sample.csv", "a,b")
    assert len(pc.scan(tmp_path, [bad])) == 1
    assert pc.scan(tmp_path, [good]) == []


def test_iban_like_numbers_are_rejected(tmp_path: Path) -> None:
    iban = "PL" + "61" + " 1090 1014 0000 0712 1981 2874"
    found = pc.scan(tmp_path, [write(tmp_path, "notes.md", f"pay to {iban}")])
    assert "IBAN-like number" in rules(found)


def test_account_numbers_are_rejected(tmp_path: Path) -> None:
    found = pc.scan(tmp_path, [write(tmp_path, "notes.md", "My account is " + "1234" + "5678")])
    assert any("account" in r for r in rules(found))


def test_private_keys_are_rejected(tmp_path: Path) -> None:
    header = "-----BEGIN " + "RSA PRIVATE KEY-----"
    assert pc.scan(tmp_path, [write(tmp_path, "k.txt", header)])


def test_personal_emails_are_rejected_but_noreply_and_example_are_fine(tmp_path: Path) -> None:
    bad = write(tmp_path, "a.md", "mail me: someone" + "@" + "mail.test")
    ok = write(tmp_path, "b.md", "1+x@users.noreply.github.com and a@example.com")
    assert rules(pc.scan(tmp_path, [bad])) == ["e-mail address"]
    assert pc.scan(tmp_path, [ok]) == []


def test_ignore_marker_suppresses_a_line(tmp_path: Path) -> None:
    line = "someone" + "@" + "mail.test  privacy-ignore"
    assert pc.scan(tmp_path, [write(tmp_path, "a.md", line)]) == []


def test_local_denylist_matches_whole_words_case_insensitively(tmp_path: Path) -> None:
    write(tmp_path, ".privacy-denylist.local", "# comment\nSecretCorp\n")
    hit = write(tmp_path, "a.md", "We work at secretcorp today")
    miss = write(tmp_path, "b.md", "supersecretcorporation is unrelated")
    path_hit = write(tmp_path, "docs/secretcorp-notes.md", "clean")
    assert rules(pc.scan(tmp_path, [hit])) == ["locally denylisted term"]
    assert pc.scan(tmp_path, [miss]) == []
    assert rules(pc.scan(tmp_path, [path_hit])) == ["path contains a locally denylisted term"]


def test_binary_files_only_get_path_rules(tmp_path: Path) -> None:
    binary = tmp_path / "pic.png"
    binary.write_bytes(b"\xff\xfe\x00\x01")
    assert pc.scan(tmp_path, ["pic.png"]) == []


def test_violation_string_formats_location() -> None:
    assert str(pc.Violation("a", 0, "r")) == "a: r"
    assert str(pc.Violation("a", 3, "r")) == "a:3: r"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)  # noqa: S603, S607


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    write(tmp_path, "README.md", "hello")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "init")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_cli_passes_on_a_clean_repo(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert pc.main([]) == 0
    assert "passed" in capsys.readouterr().out


def test_cli_staged_mode_only_looks_at_staged_files(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "data/db.sqlite")  # untracked and not staged -> ignored in --staged mode
    assert pc.main(["--staged"]) == 0
    git(repo, "add", "-f", "data/db.sqlite")
    assert pc.main(["--staged"]) == 1
    assert "forbidden path" in capsys.readouterr().err


def test_cli_since_mode_checks_files_changed_after_a_ref(repo: Path) -> None:
    git(repo, "switch", "-q", "-c", "feature")
    write(repo, "notes.md", "contact: someone" + "@" + "mail.test")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "add notes")
    assert pc.main(["--since", "main"]) == 1


@pytest.mark.parametrize(
    ("label", "line"),
    [
        ("nrb", "konto: " + "12 " + "3456 " * 5 + "7890"),
        ("nip", "NIP: " + "1234" + "567890"),
        ("nip dashed", "tax " + "123-456" + "-78-90"),
        ("pesel", "PESEL " + "12345" + "678901"),
        ("ksef number", "ref " + "1234567890" + "-20260101-" + "ABCDEF123456" + "-7A"),
        ("ksef token", "KSEF_TOKEN=" + "a" * 32),
    ],
)
def test_polish_identifiers_are_flagged(tmp_path: Path, label: str, line: str) -> None:
    found = pc.scan(tmp_path, [write(tmp_path, "docs/x.md", line)])
    assert found, label


def test_placeholder_nip_with_ignore_marker_is_allowed(tmp_path: Path) -> None:
    line = "NIP: " + "0" * 10 + "  privacy-ignore"
    assert not pc.scan(tmp_path, [write(tmp_path, "docs/x.md", line)])


def test_pdf_outside_fixtures_is_rejected(tmp_path: Path) -> None:
    assert pc.scan(tmp_path, [write(tmp_path, "invoice.pdf")])
