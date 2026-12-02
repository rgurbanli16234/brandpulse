"""Database engine, session factory and declarative base.

SQLite is the default (local development and the test suite); **PostgreSQL**
(e.g. Neon.tech) is supported for hosted deployments that need accounts and data
to survive restarts without a paid persistent disk. The engine is chosen from
``DATABASE_URL`` at import time.
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

logger = logging.getLogger(__name__)

settings = get_settings()


def normalize_database_url(database_url: str) -> str:
    """Return an SQLAlchemy-compatible database URL.

    Managed Postgres providers (Neon, Render, Heroku, ...) hand out URLs starting
    with ``postgres://``, which SQLAlchemy 2.x no longer understands. Such URLs —
    and bare ``postgresql://`` ones — are rewritten to the **psycopg (v3)** dialect
    so the sync engine always uses the driver we install in ``requirements.txt``.
    """
    if database_url.startswith("postgres://"):
        return "postgresql+psycopg://" + database_url[len("postgres://") :]
    if database_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + database_url[len("postgresql://") :]
    return database_url


def is_postgresql(database_url: str | None = None) -> bool:
    """True when the configured database is PostgreSQL (any URL form)."""
    url = (database_url or settings.database_url).strip().lower()
    return url.startswith(("postgres://", "postgresql://", "postgresql+"))


_DATABASE_URL = normalize_database_url(settings.database_url)
_IS_SQLITE = _DATABASE_URL.startswith("sqlite")
_IS_POSTGRESQL = _DATABASE_URL.startswith("postgresql")

if _IS_SQLITE:
    # check_same_thread=False lets one SQLite connection be used across threads
    # (APScheduler jobs); timeout=30 makes a concurrent writer wait for the lock
    # instead of failing at once with "database is locked".
    _connect_args: dict[str, object] = {"check_same_thread": False, "timeout": 30}
    _engine_kwargs: dict[str, object] = {}
elif _IS_POSTGRESQL:
    # Serverless Postgres (Neon) drops idle connections and can auto-suspend, so a
    # pooled connection may be dead before it is reused. pool_pre_ping validates it
    # (reconnecting transparently) and pool_recycle retires connections after 5 min.
    _connect_args = {}
    _engine_kwargs = {"pool_pre_ping": True, "pool_recycle": 300}
else:
    _connect_args = {}
    _engine_kwargs = {}

engine = create_engine(
    _DATABASE_URL, connect_args=_connect_args, future=True, **_engine_kwargs
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


if _IS_SQLITE:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
        """Apply the SQLite settings a single-writer deployment needs.

        * ``journal_mode=WAL`` lets readers run while a writer is active.
        * ``busy_timeout=30000`` waits up to 30 s for a lock instead of failing
          with "database is locked".
        * ``synchronous=NORMAL`` is the safe, fast companion to WAL.
        * ``foreign_keys=ON`` makes the ``ON DELETE CASCADE`` rules actually fire.
        """
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a request-scoped session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def sqlite_file_path(database_url: str) -> Path | None:
    """Return the on-disk path for a file-based SQLite URL, or None for in-memory."""
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        return None
    raw = database_url[len(prefix) :]
    if not raw or raw.startswith(":memory:"):
        return None
    return Path(raw)


def database_is_persistent() -> bool:
    """True when the SQLite file lives under the configured persistent disk."""
    path = sqlite_file_path(settings.database_url)
    if path is None:
        return False
    data_dir = Path(settings.data_dir).expanduser().resolve()
    resolved = path.expanduser()
    if not resolved.is_absolute():
        resolved = (Path.cwd() / resolved).resolve()
    else:
        resolved = resolved.resolve()
    return resolved.is_relative_to(data_dir)


def assert_database_location() -> None:
    """Guard production against a database that silently loses data.

    * **PostgreSQL** (e.g. Neon) is an external service that persists data on its
      own, so any ``postgresql://`` URL is always allowed in production — no
      ``/var/data`` and no ``ALLOW_EPHEMERAL_DB`` needed.
    * A file-based **SQLite** database must live under ``DATA_DIR`` (the persistent
      disk) — unless the operator explicitly opts in with ``ALLOW_EPHEMERAL_DB=true``
      (the Render free plan ships without a disk), in which case we boot but warn
      loudly that data is lost on restart/redeploy.
    """
    if is_postgresql():
        return
    path = sqlite_file_path(settings.database_url)
    if path is None:
        return
    if not (settings.is_production and settings.enforce_persistent_disk):
        return
    if database_is_persistent():
        return
    if settings.allow_ephemeral_db:
        logger.warning(
            "EPHEMERAL DATABASE: %s is outside the persistent disk '%s', but "
            "ALLOW_EPHEMERAL_DB is set. Accounts, mentions, keywords and alerts "
            "will be LOST on every restart or redeploy.",
            path,
            settings.data_dir,
        )
        return
    raise RuntimeError(
        "Refusing to start: DATABASE_URL points to "
        f"'{path}', which is outside the persistent disk '{settings.data_dir}'. "
        "Set DATABASE_URL=sqlite:////var/data/brandpulse.db (and mount the disk) so "
        "data survives restarts, or set ALLOW_EPHEMERAL_DB=true to run without a disk."
    )


# Columns added after the app's first release. ``create_all`` only creates *missing
# tables, so a column added to an existing table must be applied explicitly (this
# project intentionally ships no Alembic migrations). Each entry is
# ``(table, column, ddl_type, default_sql)``.
_ADDED_COLUMNS: tuple[tuple[str, str, str, str], ...] = (
    ("business_profiles", "auto_reply_mode", "VARCHAR(20)", "'manual'"),
    ("mention_replies", "auto_sent", "BOOLEAN", "false"),
)


def run_schema_upgrades() -> None:
    """Add any column introduced after a database was first provisioned.

    Safe on every boot and on both SQLite and PostgreSQL: a column is only added
    when it is genuinely missing, so existing accounts and data are preserved.
    """
    inspector = inspect(engine)
    for table, column, ddl_type, default in _ADDED_COLUMNS:
        try:
            existing = {col["name"] for col in inspector.get_columns(table)}
        except Exception:  # table not created yet -> create_all already covers it
            continue
        if column in existing:
            continue
        with engine.begin() as connection:
            connection.execute(
                text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type} DEFAULT {default}")
            )
        logger.info("Schema upgrade applied: added %s.%s", table, column)


def init_db() -> None:
    """Create the database directory and tables if they do not exist."""
    assert_database_location()
    path = sqlite_file_path(settings.database_url)
    if path is not None:
        # A missing parent directory makes SQLite fail with "unable to open
        # database file" on the first write; create it up front.
        path.parent.mkdir(parents=True, exist_ok=True)

    from . import models  # noqa: F401  (ensure models are imported before create_all)

    Base.metadata.create_all(bind=engine)
    run_schema_upgrades()


def dispose_engine() -> None:
    """Close pooled connections (SQLite WAL checkpoint / Postgres pool teardown)."""
    engine.dispose()
