"""SentrioPulse FastAPI application entrypoint."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import text

from .api import admin as admin_api
from .api import alerts as alerts_api
from .api import analytics as analytics_api
from .api import analyze as analyze_api
from .api import auth as auth_api
from .api import business as business_api
from .api import demo as demo_api
from .api import keywords as keywords_api
from .api import mentions as mentions_api
from .api import replies as replies_api
from .api import social as social_api
from .api import sources as sources_api
from .api import threads as threads_api
from .config import get_settings
from .db import (
    SessionLocal,
    database_is_persistent,
    dispose_engine,
    engine,
    init_db,
    is_postgresql,
    sqlite_file_path,
)
from .services.scheduler import shutdown_scheduler, start_scheduler

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"
APP_VERSION = "0.1.0"


def _seed_demo_data() -> None:
    """Create the optional owner account and, if enabled, the demo data."""
    from .seed.startup import seed_account_if_configured, seed_demo_if_empty

    with SessionLocal() as db:
        seed_account_if_configured(db)
        if get_settings().auto_seed:
            seed_demo_if_empty(db)


def _safe_seed_demo_data() -> None:
    """Background wrapper: a failed seed must never stop the API from serving."""
    try:
        _seed_demo_data()
    except Exception:  # noqa: BLE001 - log and keep going
        logger.exception("Demo auto-seed failed; continuing with an empty database.")


def _describe_database() -> str:
    """Human-readable database backend + whether it persists across restarts.

    A PostgreSQL URL is never printed: it contains credentials. Only the backend
    name and the fact that it is external/persistent are logged.
    """
    if is_postgresql():
        return "Database backend: PostgreSQL (persistent external)"
    path = sqlite_file_path(get_settings().database_url)
    if path is None:
        return f"Database file: {get_settings().database_url} (persistent: n/a)"
    on_disk = "yes" if database_is_persistent() else "NO"
    return f"Database file: {path} (persistent disk: {on_disk})"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    init_db()
    logger.info(
        "SentrioPulse v%s starting — environment=%s analyzer=%s port=%s "
        "frontend_dir=%s auto_seed=%s scheduler=%s",
        APP_VERSION,
        settings.environment,
        settings.analyzer,
        os.environ.get("PORT", "(uvicorn default)"),
        settings.frontend_dir or "(api only)",
        settings.auto_seed,
        settings.enable_scheduler,
    )
    logger.info("%s", _describe_database())
    # A configured owner account is created eagerly; the (heavier) demo seed runs
    # in a background thread so a slow first-run analysis never delays the port
    # opening or the platform's health check.
    if settings.seed_account_email or settings.auto_seed:
        threading.Thread(target=_safe_seed_demo_data, name="startup-seed", daemon=True).start()
    start_scheduler()
    try:
        yield
    finally:
        shutdown_scheduler()
        # Close pooled connections so SQLite checkpoints WAL cleanly on shutdown.
        dispose_engine()


def _mount_frontend(app: FastAPI, directory: str) -> None:
    """Serve an already-built SPA from the same origin as the API.

    Registered last so the API routes, ``/health`` and the docs take precedence. Any
    path under the build directory is served as-is; anything else falls back to
    ``index.html`` so client-side routes (e.g. ``/dashboard``) deep-link correctly.
    """
    dist = Path(directory).expanduser().resolve()
    index = dist / "index.html"
    if not index.is_file():
        logger.warning("FRONTEND_DIR=%s has no index.html; serving the API only.", dist)
        return

    @app.get("/{spa_path:path}", include_in_schema=False)
    def serve_spa(spa_path: str) -> FileResponse:
        if spa_path == "api" or spa_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (dist / spa_path).resolve()
        if spa_path and candidate.is_file() and candidate.is_relative_to(dist):
            return FileResponse(candidate)
        return FileResponse(index)

    logger.info("Serving the built frontend from %s", dist)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=f"{settings.app_name} API",
        version=APP_VERSION,
        description="Real-time brand sentiment & complaint monitoring for small and medium businesses.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_origin_regex=settings.effective_cors_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        """Add conservative security headers to every response.

        HSTS is only meaningful (and only safe) over HTTPS, so it is added in
        production; the other headers are harmless everywhere.
        """
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        if settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    app.include_router(auth_api.router, prefix=API_PREFIX)
    app.include_router(admin_api.router, prefix=API_PREFIX)
    app.include_router(analyze_api.router, prefix=API_PREFIX)
    app.include_router(mentions_api.router, prefix=API_PREFIX)
    app.include_router(demo_api.router, prefix=API_PREFIX)
    app.include_router(threads_api.router, prefix=API_PREFIX)
    app.include_router(alerts_api.router, prefix=API_PREFIX)
    app.include_router(analytics_api.router, prefix=API_PREFIX)
    app.include_router(keywords_api.router, prefix=API_PREFIX)
    app.include_router(sources_api.router, prefix=API_PREFIX)
    app.include_router(business_api.router, prefix=API_PREFIX)
    app.include_router(replies_api.router, prefix=API_PREFIX)
    app.include_router(social_api.router, prefix=API_PREFIX)

    @app.get("/health", tags=["meta"])
    def health(response: Response, db: bool = False) -> dict[str, str]:
        """Liveness probe that does NOT touch the database by default.

        UptimeRobot pings this every 5 minutes to keep the Render web service awake
        24/7. Leaving the database out of the default path means the pings never
        open a connection, so a serverless Postgres such as Neon can scale to zero
        between real user requests (saving its free compute hours). Pass
        ``?db=true`` to force an explicit connectivity check.
        """
        payload = {
            "status": "ok",
            "app": settings.app_name,
            "environment": settings.environment,
            "analyzer": settings.analyzer,
            "database": "not_checked",
        }
        if not db:
            return payload
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            payload["database"] = "ok"
        except Exception:
            logger.exception("Health check: the database is not reachable.")
            payload["status"] = "error"
            payload["database"] = "unreachable"
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return payload

    if settings.frontend_dir:
        _mount_frontend(app, settings.frontend_dir)

    return app


app = create_app()
