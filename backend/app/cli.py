"""Small backup CLI for hosted deployments (no shell tooling required).

Usage (from the ``backend`` directory of the container / Render shell)::

    python -m app.cli backup create
    python -m app.cli backup list
    python -m app.cli backup restore latest
    python -m app.cli backup restore brandpulse-20260101-030000.db

It talks to the same SQLite file as the app, so it works while the service is
running (the sqlite3 online backup API needs no file locks).
"""

from __future__ import annotations

import argparse
import logging
import sys

from .services.backup import create_backup, list_backups, restore_backup


def _cmd_create() -> int:
    path = create_backup()
    if path is None:
        print("No backup created (database is not a local SQLite file).")
        return 1
    print(f"Backup created: {path}")
    return 0


def _cmd_list() -> int:
    backups = list_backups()
    if not backups:
        print("No backups yet.")
        return 0
    for backup in backups:
        print(backup.name)
    return 0


def _cmd_restore(target: str) -> int:
    backups = list_backups()
    if not backups:
        print("No backups to restore from.")
        return 1
    if target in {"latest", "newest"}:
        chosen = backups[0]
    else:
        matches = [b for b in backups if b.name == target]
        if not matches:
            print(f"Backup not found: {target}")
            return 1
        chosen = matches[0]
    restore_backup(chosen)
    print(f"Restored from: {chosen.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(prog="app.cli", description="SentrioPulse admin CLI.")
    sub = parser.add_subparsers(dest="group", required=True)

    backup = sub.add_parser("backup", help="Create, list or restore database backups.")
    backup_sub = backup.add_subparsers(dest="action", required=True)
    backup_sub.add_parser("create", help="Write a consistent backup now.")
    backup_sub.add_parser("list", help="List the available backups (newest first).")
    restore = backup_sub.add_parser("restore", help="Restore the database from a backup.")
    restore.add_argument("name", help="Backup file name, or 'latest'.")

    args = parser.parse_args(argv)

    if args.group == "backup":
        if args.action == "create":
            return _cmd_create()
        if args.action == "list":
            return _cmd_list()
        if args.action == "restore":
            return _cmd_restore(args.name)

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
