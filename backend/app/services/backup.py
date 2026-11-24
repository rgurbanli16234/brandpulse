"""Consistent SQLite backups using the sqlite3 online backup API.

Backups are written to ``<DATA_DIR>/backups`` (on the Render persistent disk) and
pruned to the last ``BACKUPS_KEEP`` files. The backup API needs no file locks and
is safe while the app is running.

When ``DATABASE_URL`` points at PostgreSQL (e.g. Neon.tech) there is no local file
to copy — the provider performs its own backups — so every function here becomes a
no-op with an informational log.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..config import get_settings
from ..db import database_is_persistent, dispose_engine, is_postgresql, sqlite_file_path

logger = logging.getLogger(__name__)

BACKUP_PREFIX = "brandpulse-"


def _is_ephemeral() -> bool:
    """True when production runs without a persistent disk (Render free plan).

    Backups then live on the same ephemeral filesystem as the database, so they
    are lost on restart too and must not accumulate.
    """
    settings = get_settings()
    return settings.is_production and settings.allow_ephemeral_db and not database_is_persistent()


def database_path() -> Path | None:
    """The live SQLite file path, or None when the DB is not file-based."""
    return sqlite_file_path(get_settings().database_url)


def backup_dir() -> Path:
    directory = Path(get_settings().data_dir).expanduser() / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def list_backups() -> list[Path]:
    """Backups newest-first."""
    directory = backup_dir()
    files = sorted(directory.glob(f"{BACKUP_PREFIX}*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files


def create_backup() -> Path | None:
    """Write a consistent copy of the database and prune old backups.

    A file copy only makes sense for SQLite. On PostgreSQL (e.g. Neon) the provider
    handles backups and point-in-time recovery, so this is skipped with a log line.
    """
    if is_postgresql():
        logger.info(
            "Database backend is PostgreSQL (persistent external): backups are managed "
            "by the provider, so the file-based SQLite backup is skipped."
        )
        return None
    source = database_path()
    if source is None:
        logger.info("Backups are only supported for a file-based SQLite database; skipping.")
        return None
    if not source.exists():
        logger.warning("Cannot back up: database file %s does not exist yet.", source)
        return None

    settings = get_settings()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    destination = backup_dir() / f"{BACKUP_PREFIX}{timestamp}.db"

    src = sqlite3.connect(str(source))
    try:
        dst = sqlite3.connect(str(destination))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()

    logger.info("Backup written: %s", destination.name)
    # Without a persistent disk the backup sits on the same ephemeral filesystem as
    # the database, so it dies with the container and must not accumulate.
    if _is_ephemeral():
        logger.warning(
            "No persistent disk: this backup is stored on the temporary filesystem and "
            "is lost on restart/redeploy, so backups are meaningless here. Keeping at "
            "most one copy."
        )
        _prune(1)
    else:
        _prune(settings.backups_keep)
    return destination


def _prune(keep: int) -> None:
    for old in list_backups()[max(1, keep) :]:
        try:
            old.unlink()
            logger.info("Pruned old backup: %s", old.name)
        except OSError:
            logger.warning("Could not delete old backup %s.", old.name)


def restore_backup(backup: Path) -> None:
    """Restore the database from a backup file. Stops writes first (dispose engine)."""
    source = database_path()
    if source is None:
        raise RuntimeError("Restore is only supported for a file-based SQLite database.")
    backup = Path(backup)
    if not backup.is_file():
        raise FileNotFoundError(f"Backup file not found: {backup}")
    if backup.parent.resolve() != backup_dir().resolve():
        raise ValueError("Refusing to restore from outside the backups directory.")

    # Drop pooled connections so the restore cannot race with an in-flight write.
    dispose_engine()
    src = sqlite3.connect(str(backup))
    try:
        dst = sqlite3.connect(str(source))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    logger.info("Database restored from %s.", backup.name)


def run_scheduled_backup() -> Path | None:
    """Create a backup when the newest one is older than the interval."""
    if is_postgresql():
        # Return before ``list_backups()`` so no backup directory is created on a
        # filesystem that has no disk (Render free plan).
        logger.info("Skipping the scheduled SQLite backup: PostgreSQL manages backups.")
        return None
    settings = get_settings()
    existing = list_backups()
    if existing:
        age = datetime.now(timezone.utc) - datetime.fromtimestamp(
            existing[0].stat().st_mtime, tz=timezone.utc
        )
        if age < timedelta(hours=settings.backup_interval_hours):
            return None
    return create_backup()
