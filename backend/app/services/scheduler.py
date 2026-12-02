"""Background jobs (APScheduler): pull enabled sources, sync Instagram, run the pipeline.

The jobs run in-process every ``PIPELINE_INTERVAL_MINUTES`` /
``INSTAGRAM_SYNC_INTERVAL_MINUTES`` minutes. They are idempotent — mentions are
deduplicated and only new complaints are clustered — so overlapping or missed runs
are harmless.
"""

from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from ..config import get_settings
from ..db import SessionLocal, is_postgresql
from ..models import Business, SocialConnection
from .backup import run_scheduled_backup
from .ingest import sync_business_sources
from .instagram_sync import sync_connection
from .pipeline import run_pipeline

logger = logging.getLogger(__name__)

JOB_ID = "pipeline"
BACKUP_JOB_ID = "backup"
INSTAGRAM_JOB_ID = "instagram"
# The backup job ticks hourly; ``run_scheduled_backup`` only writes a file when the
# newest backup is older than BACKUP_INTERVAL_HOURS, so this survives restarts.
BACKUP_CHECK_MINUTES = 60

_scheduler: BackgroundScheduler | None = None


def run_scheduled_sync() -> dict[str, int]:
    """One tick: sync sources and run the pipeline for every business.

    Each business is isolated so one failing source or tenant cannot abort the
    whole tick or surface as an unhandled scheduler error.
    """
    businesses = mentions = 0
    with SessionLocal() as db:
        for business in db.scalars(select(Business)).all():
            businesses += 1
            try:
                mentions += sync_business_sources(db, business.id)
                run_pipeline(db, business.id)
            except Exception:
                db.rollback()
                logger.exception("Scheduled sync failed for business %s.", business.id)
    if mentions:
        logger.info("Scheduled sync: %s new mention(s) across %s business(es).", mentions, businesses)
    return {"businesses": businesses, "mentions": mentions}


def run_scheduled_instagram_sync() -> dict[str, int]:
    """One tick: pull new Instagram comments for every connected account.

    The shared :func:`sync_connection` runs the analyzer and applies the business's
    Auto-Reply mode, so a background tick behaves exactly like a manual sync. Each
    connection is isolated so one failing account cannot abort the whole tick.
    """
    connections = imported = auto_replied = 0
    with SessionLocal() as db:
        rows = db.scalars(
            select(SocialConnection).where(
                SocialConnection.provider == "instagram",
                SocialConnection.access_token.is_not(None),
                SocialConnection.external_account_id.is_not(None),
            )
        ).all()
        for connection in rows:
            connections += 1
            try:
                outcome = sync_connection(db, connection)
                imported += outcome.imported
                auto_replied += outcome.auto_replied
            except Exception:
                db.rollback()
                logger.exception(
                    "Scheduled Instagram sync failed for business %s.", connection.business_id
                )
    if imported or auto_replied:
        logger.info(
            "Instagram sync: %s new comment(s), %s auto-replied across %s account(s).",
            imported,
            auto_replied,
            connections,
        )
    return {"connections": connections, "imported": imported, "auto_replied": auto_replied}


def run_scheduled_backup_job() -> None:
    """Wrapper: a failed backup must never surface as an unhandled scheduler error."""
    try:
        run_scheduled_backup()
    except Exception:  # noqa: BLE001 - backups are best-effort
        logger.exception("Scheduled backup failed.")


def start_scheduler() -> BackgroundScheduler | None:
    """Start the background scheduler (no-op when disabled or already running).

    A scheduler failure must never stop the API from serving, so any error is
    logged and swallowed.
    """
    global _scheduler
    settings = get_settings()
    if not settings.enable_scheduler:
        logger.info("Scheduler disabled (ENABLE_SCHEDULER=false).")
        return None
    if _scheduler is not None:
        return _scheduler

    try:
        scheduler = BackgroundScheduler(daemon=True)
        scheduler.add_job(
            run_scheduled_sync,
            "interval",
            minutes=settings.pipeline_interval_minutes,
            id=JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Poll connected Instagram accounts and apply each business's Auto-Reply mode.
        scheduler.add_job(
            run_scheduled_instagram_sync,
            "interval",
            minutes=settings.instagram_sync_interval_minutes,
            id=INSTAGRAM_JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        if is_postgresql():
            # No local file to copy: Neon/Render Postgres handle backups natively, so
            # the SQLite file-backup job is not registered at all.
            logger.info(
                "PostgreSQL detected: the file-based backup job is disabled "
                "(backups are managed by the database provider)."
            )
        else:
            scheduler.add_job(
                run_scheduled_backup_job,
                "interval",
                minutes=BACKUP_CHECK_MINUTES,
                id=BACKUP_JOB_ID,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        scheduler.start()
    except Exception:
        logger.exception("Could not start the scheduler; continuing without it.")
        return None

    _scheduler = scheduler
    if is_postgresql():
        logger.info(
            "Scheduler started (pipeline every %s min, Instagram every %s min; "
            "PostgreSQL backups are provider-managed).",
            settings.pipeline_interval_minutes,
            settings.instagram_sync_interval_minutes,
        )
    else:
        logger.info(
            "Scheduler started (pipeline every %s min, Instagram every %s min, "
            "backups checked hourly, keep %s).",
            settings.pipeline_interval_minutes,
            settings.instagram_sync_interval_minutes,
            settings.backups_keep,
        )
    return _scheduler


def shutdown_scheduler() -> None:
    """Stop the background scheduler if it is running."""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
