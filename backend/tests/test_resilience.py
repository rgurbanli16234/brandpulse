"""Regression tests for the startup / transport bugs fixed in this pass.

Each test pins one behaviour that was broken or missing before:
  * /health must stay lightweight by default and verify the database only on demand;
  * a missing SQLite directory must be created instead of crashing;
  * production must refuse an insecure JWT secret and must not inherit the
    development CORS regex;
  * production must accept a PostgreSQL URL (e.g. Neon) without a persistent disk;
  * one failing tenant must not abort a scheduler tick;
  * the startup demo seed must be idempotent.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, func, select

from app import db as db_module
from app import main as main_module
from app.config import DEV_CORS_ORIGIN_REGEX, DEV_JWT_SECRET, Settings, get_settings
from app.models import Business, Mention, User
from app.seed.startup import seed_account_if_configured, seed_demo_if_empty
from app.services import backup as backup_module
from app.services import scheduler as scheduler_module

API = "/api/v1"
STRONG_SECRET = "a-very-long-random-production-secret-0123456789"


# --------------------------------------------------------------------------- /health
def test_health_is_lightweight_by_default(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ping without ?db=true must answer 200 WITHOUT touching the database.

    UptimeRobot polls /health every 5 minutes; keeping the DB out of that path lets
    a serverless Postgres (Neon) scale to zero between real requests.
    """

    class _BrokenEngine:
        def connect(self):
            raise RuntimeError("the default health check must not connect")

    monkeypatch.setattr(main_module, "engine", _BrokenEngine())
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["database"] == "not_checked"


def test_health_reports_the_database_when_asked(client: TestClient) -> None:
    """?db=true forces the explicit connectivity check."""
    response = client.get("/health", params={"db": "true"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["environment"]
    assert body["analyzer"]


def test_health_returns_503_when_the_database_is_unreachable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A broken database must fail the explicit check instead of reporting "ok"."""

    class _BrokenEngine:
        def connect(self):
            raise RuntimeError("database is gone")

    monkeypatch.setattr(main_module, "engine", _BrokenEngine())
    response = client.get("/health", params={"db": "true"})

    assert response.status_code == 503
    assert response.json()["status"] == "error"
    assert response.json()["database"] == "unreachable"


# --------------------------------------------------------------------------- SQLite path
@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("sqlite:////app/data/brandpulse.db", Path("/app/data/brandpulse.db")),
        ("sqlite:///./brandpulse.db", Path("./brandpulse.db")),
        ("sqlite:///:memory:", None),
        ("postgresql://user:pw@host/db", None),
    ],
)
def test_sqlite_file_path_parsing(url: str, expected: Path | None) -> None:
    assert db_module.sqlite_file_path(url) == expected


def test_init_db_creates_a_missing_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pointing DATABASE_URL at a missing folder must not crash on first write."""
    db_file = tmp_path / "nested" / "deeper" / "brandpulse.db"
    url = f"sqlite:///{db_file.as_posix()}"

    monkeypatch.setattr(db_module.settings, "database_url", url)
    monkeypatch.setattr(
        db_module,
        "engine",
        create_engine(url, connect_args={"check_same_thread": False}, future=True),
    )
    assert not db_file.parent.exists()

    db_module.init_db()

    assert db_file.exists(), "init_db should create the database directory and tables"


# --------------------------------------------------------------------------- PostgreSQL
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "postgres://u:p@ep-cool.neon.tech/neondb",
            "postgresql+psycopg://u:p@ep-cool.neon.tech/neondb",
        ),
        ("postgresql://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
        ("postgresql+psycopg://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
        ("sqlite:///./brandpulse.db", "sqlite:///./brandpulse.db"),
    ],
)
def test_normalize_database_url(raw: str, expected: str) -> None:
    """Every managed-Postgres URL form must resolve to the psycopg (v3) dialect."""
    assert db_module.normalize_database_url(raw) == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("postgres://u:p@host/db", True),
        ("postgresql://u:p@host/db", True),
        ("postgresql+psycopg://u:p@host/db", True),
        ("sqlite:///./brandpulse.db", False),
    ],
)
def test_is_postgresql(url: str, expected: bool) -> None:
    assert db_module.is_postgresql(url) is expected


def test_production_allows_postgresql_without_a_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    """A PostgreSQL (Neon) URL must boot in production with no disk and no opt-in.

    PostgreSQL is an external, persistent service, so it is allowed without
    ``/var/data`` and without ``ALLOW_EPHEMERAL_DB``.
    """
    monkeypatch.setattr(db_module.settings, "environment", "production")
    monkeypatch.setattr(db_module.settings, "enforce_persistent_disk", True)
    monkeypatch.setattr(db_module.settings, "allow_ephemeral_db", False)
    monkeypatch.setattr(db_module.settings, "data_dir", "/var/data")
    monkeypatch.setattr(
        db_module.settings,
        "database_url",
        "postgresql://user:secret-pw@ep-cool.neon.tech/neondb",
    )

    # Must not raise: an external Postgres database is always allowed.
    db_module.assert_database_location()


def test_sqlite_file_backup_is_skipped_on_postgresql(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With PostgreSQL there is no local file to copy, so backups are a no-op."""
    monkeypatch.setattr(db_module.settings, "database_url", "postgresql://u:p@host/db")
    monkeypatch.setattr(db_module.settings, "data_dir", str(tmp_path / "var-data"))

    assert backup_module.create_backup() is None
    assert backup_module.run_scheduled_backup() is None
    # Nothing is written and no backup directory is created on a disk-less host.
    assert not (tmp_path / "var-data" / "backups").exists()


# --------------------------------------------------------------------------- production guards
def test_production_rejects_the_development_jwt_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="production", jwt_secret=DEV_JWT_SECRET)


def test_production_rejects_a_short_jwt_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="production", jwt_secret="too-short")


def test_production_accepts_a_long_random_jwt_secret() -> None:
    settings = Settings(environment="production", jwt_secret=STRONG_SECRET)
    assert settings.is_production is True


def test_development_does_not_reject_the_default_secret() -> None:
    # The dev config must keep booting without a JWT_SECRET (conftest sets one, so
    # assert on the guard's outcome rather than on the environment-injected value).
    assert Settings(environment="development").is_production is False


def test_production_does_not_inherit_the_development_cors_regex() -> None:
    production = Settings(environment="production", jwt_secret=STRONG_SECRET)
    assert production.effective_cors_origin_regex is None

    development = Settings(environment="development")
    assert development.effective_cors_origin_regex == DEV_CORS_ORIGIN_REGEX


def test_production_honours_an_explicit_cors_regex() -> None:
    settings = Settings(
        environment="production",
        jwt_secret=STRONG_SECRET,
        cors_origin_regex=r"https://app\.example\.com",
    )
    assert settings.effective_cors_origin_regex == r"https://app\.example\.com"


# --------------------------------------------------------------------------- ephemeral database
def _make_ephemeral(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, allowed: bool) -> None:
    """Point the app at a production DB outside DATA_DIR with/without the opt-in."""
    monkeypatch.setattr(db_module.settings, "environment", "production")
    monkeypatch.setattr(db_module.settings, "enforce_persistent_disk", True)
    monkeypatch.setattr(db_module.settings, "allow_ephemeral_db", allowed)
    monkeypatch.setattr(db_module.settings, "data_dir", str(tmp_path / "var-data"))
    db_file = tmp_path / "tmp" / "brandpulse.db"
    monkeypatch.setattr(db_module.settings, "database_url", f"sqlite:///{db_file.as_posix()}")


def test_production_rejects_an_ephemeral_database_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the opt-in, a DB outside DATA_DIR must still refuse to start."""
    _make_ephemeral(monkeypatch, tmp_path, allowed=False)

    with pytest.raises(RuntimeError):
        db_module.assert_database_location()


def test_production_allows_an_ephemeral_database_when_opted_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ALLOW_EPHEMERAL_DB=true (Render free plan) boots on a non-persistent path."""
    _make_ephemeral(monkeypatch, tmp_path, allowed=True)

    # Must not raise: it logs a warning instead and lets the app boot.
    db_module.assert_database_location()


# --------------------------------------------------------------------------- scheduler
def test_scheduler_tick_survives_a_failing_business(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One exploding tenant must not abort the whole tick."""

    def _boom(*_args, **_kwargs):
        raise RuntimeError("source connector exploded")

    monkeypatch.setattr(scheduler_module, "sync_business_sources", _boom)

    result = scheduler_module.run_scheduled_sync()

    assert result["businesses"] >= 1
    assert result["mentions"] == 0


# --------------------------------------------------------------------------- demo seed
def test_seed_demo_is_idempotent(db) -> None:
    """The AUTO_SEED path must seed once and then report "already seeded"."""
    assert seed_demo_if_empty(db) is True
    assert seed_demo_if_empty(db) is False
    assert db.scalar(select(Business).limit(1)) is not None


def test_seed_demo_skips_when_a_business_already_exists(db, auth: dict[str, str]) -> None:
    # ``auth`` registers a business, so the demo seed must be a no-op.
    assert seed_demo_if_empty(db) is False


def test_seed_account_creates_the_owner_with_demo_data(
    db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SEED_ACCOUNT_* must create the account AND populate its demo dashboard."""
    settings = get_settings()
    monkeypatch.setattr(settings, "seed_account_email", "owner@example.com")
    monkeypatch.setattr(settings, "seed_account_password", "s3cret-owner-pass")

    assert seed_account_if_configured(db) is True
    # Idempotent: a second call finds the account and must not duplicate it.
    assert seed_account_if_configured(db) is True

    owner = db.scalar(select(User).where(User.email == "owner@example.com"))
    assert owner is not None
    assert (
        db.scalar(select(func.count()).select_from(User).where(User.email == "owner@example.com"))
        == 1
    )
    mentions = db.scalar(
        select(func.count()).select_from(Mention).where(Mention.business_id == owner.business_id)
    )
    assert mentions and mentions > 0
