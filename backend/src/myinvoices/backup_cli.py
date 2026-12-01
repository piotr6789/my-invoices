"""Command line for backups: ``python -m myinvoices.backup_cli create|list|restore <file>``."""

import argparse
import sys
from datetime import datetime
from pathlib import Path

from myinvoices.config import get_settings
from myinvoices.services.backup import (
    BackupError,
    create_backup,
    list_backups,
    restore_backup,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="myinvoices-backup", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create", help="take a verified backup now")
    commands.add_parser("list", help="show existing backups")
    restore = commands.add_parser("restore", help="restore a backup (stop the app first)")
    restore.add_argument("file", help="file name inside the backups folder, or a full path")
    args = parser.parse_args(argv)

    settings = get_settings()
    backup_dir = settings.data_dir / "backups"
    now = datetime.now().astimezone()
    try:
        if args.command == "create":
            info = create_backup(settings.db_path, backup_dir, now)
            print(f"Backup created: {info.path} ({info.size_bytes} bytes)")
        elif args.command == "list":
            for item in list_backups(backup_dir):
                stamp = f"{item.created_at:%Y-%m-%d %H:%M:%S}"
                print(f"{stamp}  {item.size_bytes:>10}  {item.path.name}")
        else:
            candidate = backup_dir / args.file
            source = candidate if candidate.is_file() else Path(args.file)
            kept = restore_backup(source, settings.db_path, now)
            print(f"Restored {source.name}. Previous database kept as: {kept}")
    except BackupError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
