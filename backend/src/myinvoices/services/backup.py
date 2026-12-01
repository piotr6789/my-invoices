"""Backup and restore of the SQLite database.

Backups use SQLite's online backup API, so they are consistent while the app is running (WAL
included). Every backup is verified with ``PRAGMA integrity_check`` before it is kept, and old ones
are pruned. Restoring replaces the live file and must only be done while the app is stopped; the
previous database is kept next to it so a restore can itself be undone.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

PREFIX = "myinvoices-"
SUFFIX = ".sqlite3"
STAMP = "%Y%m%d-%H%M%S"
DEFAULT_KEEP = 14
INTERVAL = timedelta(hours=24)


class BackupError(Exception):
    """A backup could not be created, verified or restored."""


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    created_at: datetime
    size_bytes: int


def is_healthy(path: Path) -> bool:
    """True when ``path`` is a readable SQLite database that passes its own integrity check."""
    try:
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            return bool(connection.execute("PRAGMA integrity_check").fetchone() == ("ok",))
        finally:
            connection.close()
    except sqlite3.Error:
        return False


def list_backups(backup_dir: Path) -> list[BackupInfo]:
    """Existing backups, newest first."""
    found: list[BackupInfo] = []
    paths = backup_dir.glob(f"{PREFIX}*{SUFFIX}") if backup_dir.is_dir() else []
    for path in paths:
        try:
            created = datetime.strptime(  # noqa: DTZ007 - stamps are local wall-clock time
                path.name[len(PREFIX) : -len(SUFFIX)], STAMP
            )
        except ValueError:
            continue
        found.append(BackupInfo(path, created, path.stat().st_size))
    return sorted(found, key=lambda b: b.created_at, reverse=True)


def is_due(backup_dir: Path, now: datetime) -> bool:
    latest = next(iter(list_backups(backup_dir)), None)
    return latest is None or now.replace(tzinfo=None) - latest.created_at >= INTERVAL


def create_backup(
    db_path: Path, backup_dir: Path, now: datetime, keep: int = DEFAULT_KEEP
) -> BackupInfo:
    if not db_path.is_file():
        raise BackupError(f"No database at {db_path}")
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"{PREFIX}{now.strftime(STAMP)}{SUFFIX}"
    partial = target.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    source = sqlite3.connect(db_path)
    try:
        destination = sqlite3.connect(partial)
        try:
            source.backup(destination)
            # The copy inherits WAL mode; a single self-contained file is what a backup should be.
            destination.execute("PRAGMA journal_mode=DELETE")
        finally:
            destination.close()
    except sqlite3.Error as error:
        partial.unlink(missing_ok=True)
        raise BackupError(f"Backup failed: {error}") from error
    finally:
        source.close()
    if not is_healthy(partial):
        partial.unlink(missing_ok=True)
        raise BackupError("The new backup failed its integrity check and was discarded")
    partial.replace(target)
    for old in list_backups(backup_dir)[max(keep, 1) :]:
        old.path.unlink(missing_ok=True)
    return BackupInfo(target, now.replace(tzinfo=None), target.stat().st_size)


def restore_backup(backup: Path, db_path: Path, now: datetime) -> Path | None:
    """Replace ``db_path`` with ``backup``. Returns where the previous database was kept."""
    if not is_healthy(backup):
        raise BackupError(f"{backup} is not a healthy database; nothing was changed")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    kept: Path | None = None
    if db_path.exists():
        kept = db_path.with_name(f"{db_path.stem}.before-restore-{now.strftime(STAMP)}{SUFFIX}")
        db_path.replace(kept)
    for extra in ("-wal", "-shm"):
        Path(f"{db_path}{extra}").unlink(missing_ok=True)
    staging = db_path.with_suffix(".restoring")
    staging.write_bytes(backup.read_bytes())
    staging.replace(db_path)
    return kept
