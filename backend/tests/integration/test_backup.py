"""Backups are consistent, verified, pruned and restorable."""

import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from myinvoices.backup_cli import main
from myinvoices.config import Settings, get_settings
from myinvoices.services.backup import (
    BackupError,
    create_backup,
    is_due,
    is_healthy,
    list_backups,
    restore_backup,
)

NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)


def make_db(path: Path, value: str = "one") -> Path:
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA journal_mode=WAL")  # like the real database
        connection.execute("CREATE TABLE IF NOT EXISTS t (v TEXT)")
        connection.execute("DELETE FROM t")
        connection.execute("INSERT INTO t VALUES (?)", (value,))
        connection.commit()
    finally:
        connection.close()
    return path


def read(path: Path) -> str:
    connection = sqlite3.connect(path)
    try:
        return str(connection.execute("SELECT v FROM t").fetchone()[0])
    finally:
        connection.close()


def test_a_backup_holds_the_data_and_is_healthy(tmp_path: Path) -> None:
    db = make_db(tmp_path / "live.sqlite3")
    info = create_backup(db, tmp_path / "backups", NOW)
    assert info.path.name == "myinvoices-20261201-100000.sqlite3"
    assert is_healthy(info.path)
    assert read(info.path) == "one"
    assert [f.name for f in (tmp_path / "backups").iterdir()] == [info.path.name]


def test_missing_database_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(BackupError):
        create_backup(tmp_path / "nope.sqlite3", tmp_path / "b", NOW)


def test_old_backups_are_pruned_keeping_the_newest(tmp_path: Path) -> None:
    db = make_db(tmp_path / "live.sqlite3")
    for day in range(5):
        create_backup(db, tmp_path / "b", NOW + timedelta(days=day), keep=3)
    kept = list_backups(tmp_path / "b")
    assert [b.created_at.day for b in kept] == [5, 4, 3]


def test_a_backup_is_due_after_a_day(tmp_path: Path) -> None:
    db = make_db(tmp_path / "live.sqlite3")
    assert is_due(tmp_path / "b", NOW)
    create_backup(db, tmp_path / "b", NOW)
    assert not is_due(tmp_path / "b", NOW + timedelta(hours=23))
    assert is_due(tmp_path / "b", NOW + timedelta(hours=24))


def test_restore_brings_back_old_data_and_keeps_the_current_database(tmp_path: Path) -> None:
    db = make_db(tmp_path / "live.sqlite3", "before")
    backup = create_backup(db, tmp_path / "b", NOW).path
    make_db(db, "after")
    kept = restore_backup(backup, db, NOW + timedelta(minutes=5))
    assert read(db) == "before"
    assert kept is not None
    assert read(kept) == "after"


def test_restore_refuses_a_corrupt_file_and_changes_nothing(tmp_path: Path) -> None:
    db = make_db(tmp_path / "live.sqlite3", "keep")
    bad = tmp_path / "bad.sqlite3"
    bad.write_bytes(b"this is not a database" * 50)
    with pytest.raises(BackupError):
        restore_backup(bad, db, NOW)
    assert read(db) == "keep"


def test_unlisted_files_in_the_backup_folder_are_ignored(tmp_path: Path) -> None:
    folder = tmp_path / "b"
    folder.mkdir()
    (folder / "myinvoices-notadate.sqlite3").write_text("x")
    (folder / "notes.txt").write_text("x")
    assert list_backups(folder) == []


def test_cli_create_list_and_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MYINVOICES_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        make_db(tmp_path / "myinvoices.sqlite3", "cli")
        assert main(["create"]) == 0
        assert main(["list"]) == 0
        name = list_backups(tmp_path / "backups")[0].path.name
        assert name in capsys.readouterr().out
        make_db(tmp_path / "myinvoices.sqlite3", "changed")
        assert main(["restore", name]) == 0
        assert read(tmp_path / "myinvoices.sqlite3") == "cli"
        assert main(["restore", "missing.sqlite3"]) == 1
    finally:
        get_settings.cache_clear()


def test_the_app_takes_a_backup_on_start(client: object, settings: Settings) -> None:
    deadline = time.monotonic() + 5
    while not list_backups(settings.data_dir / "backups") and time.monotonic() < deadline:
        time.sleep(0.05)  # the backup runs in a background task right after startup
    assert list_backups(settings.data_dir / "backups")
