"""Mention ingestion + listing endpoints."""

from __future__ import annotations

import csv
import io
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..errors import api_error
from ..models import Mention, User
from ..schemas.mention import CsvUploadOut, ManualMentionIn, MentionOut
from ..services.ingest_guard import IngestBusyError, exclusive_ingest
from ..services.pipeline import add_mention, run_pipeline
from .deps import get_current_user

router = APIRouter(prefix="/mentions", tags=["mentions"])

# Read uploads 64 KB at a time so a large file never lands in memory in one piece.
_READ_CHUNK = 64 * 1024
_BUSY_MESSAGE = "Another import is running right now. Please try again in a moment."


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _parse_int(value: str | None) -> int:
    """Parse an optional CSV integer; blank or malformed cells become 0."""
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return 0


def _mention_count(db: Session, business_id: int) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(Mention).where(Mention.business_id == business_id)
        )
        or 0
    )


def _mention_limit_errors(current: int, limit: int) -> HTTPException:
    return api_error(
        status.HTTP_400_BAD_REQUEST,
        "mention_limit_reached",
        f"This business has reached the {limit} mention limit "
        f"({current} stored). Delete some mentions before adding more.",
    )


def _read_limited(file: UploadFile, max_bytes: int) -> bytes:
    """Read an upload in chunks, rejecting anything over ``max_bytes``.

    Synchronous on purpose: ``upload_csv`` is a plain ``def`` endpoint, so the whole
    import runs in the threadpool and never blocks the single event loop that also
    serves every other request.
    """
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = file.file.read(_READ_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise api_error(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "csv_too_large",
                f"CSV is larger than the {max_bytes // (1024 * 1024)} MB limit.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/manual", response_model=MentionOut, status_code=status.HTTP_201_CREATED)
def add_manual(
    payload: ManualMentionIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Mention:
    """Paste a single mention; it is analyzed and pushed through the pipeline."""
    limit = get_settings().limit_mentions_per_business
    current = _mention_count(db, user.business_id)
    if current >= limit:
        raise _mention_limit_errors(current, limit)

    mention = add_mention(
        db,
        user.business_id,
        text=payload.text,
        source="manual",
        author=payload.author,
        author_followers=payload.author_followers,
        url=payload.url,
        engagement=payload.engagement,
        created_at=payload.created_at,
    )
    if mention is None:
        raise api_error(status.HTTP_409_CONFLICT, "duplicate_mention", "Duplicate mention")
    run_pipeline(db, user.business_id)
    db.refresh(mention)
    return mention


def _import_csv(file: UploadFile, user: User, db: Session) -> CsvUploadOut:
    settings = get_settings()
    raw = _read_limited(file, settings.csv_max_bytes)
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw.decode("latin-1")

    reader = csv.DictReader(io.StringIO(content))
    fieldnames = {(f or "").strip().lower() for f in (reader.fieldnames or [])}
    if not fieldnames or "text" not in fieldnames:
        raise api_error(
            status.HTTP_400_BAD_REQUEST, "csv_missing_column", "CSV must contain a 'text' column"
        )

    limit = settings.limit_mentions_per_business
    current = _mention_count(db, user.business_id)
    imported = 0
    skipped = 0
    processed = 0
    for row in reader:
        if processed >= settings.csv_max_rows:
            raise api_error(
                status.HTTP_400_BAD_REQUEST,
                "csv_too_many_rows",
                f"CSV has more than {settings.csv_max_rows} data rows.",
            )
        processed += 1
        if current + imported >= limit:
            raise _mention_limit_errors(current + imported, limit)

        normalized = {(k or "").strip().lower(): (v or "") for k, v in row.items()}
        mention = add_mention(
            db,
            user.business_id,
            text=normalized.get("text", ""),
            source="csv",
            author=normalized.get("author") or None,
            author_followers=_parse_int(normalized.get("author_followers")),
            url=normalized.get("url") or None,
            engagement=_parse_int(normalized.get("engagement")),
            created_at=_parse_dt(normalized.get("created_at")),
            external_id=normalized.get("external_id") or None,
            language=normalized.get("language") or None,
        )
        if mention is None:
            skipped += 1
        else:
            imported += 1

    pipeline = run_pipeline(db, user.business_id)
    return CsvUploadOut(imported=imported, skipped=skipped, pipeline=pipeline)


@router.post("/upload-csv", response_model=CsvUploadOut)
def upload_csv(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CsvUploadOut:
    """Import mentions from a CSV file (column ``text`` is required).

    Runs in the threadpool (plain ``def``) so a large import cannot stall the single
    event loop that serves every other request on this one-worker deployment.
    """
    try:
        with exclusive_ingest():
            return _import_csv(file, user, db)
    except IngestBusyError:
        raise api_error(status.HTTP_409_CONFLICT, "ingest_busy", _BUSY_MESSAGE) from None


@router.get("", response_model=list[MentionOut])
def list_mentions(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    sentiment: str | None = None,
    topic: str | None = None,
    tier: str | None = None,
    complaint_only: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    q: str | None = None,
    limit: int = Query(default=50, le=500),
    offset: int = 0,
) -> list[Mention]:
    """List mentions with filters (sentiment, topic, tier, complaint-only, date range, search)."""
    stmt = select(Mention).where(Mention.business_id == user.business_id)
    if sentiment:
        stmt = stmt.where(Mention.sentiment_label == sentiment)
    if topic:
        stmt = stmt.where(Mention.topic == topic)
    if tier:
        stmt = stmt.where(Mention.priority_tier == tier)
    if complaint_only:
        stmt = stmt.where(Mention.is_complaint.is_(True))
    if date_from:
        stmt = stmt.where(Mention.created_at >= date_from)
    if date_to:
        stmt = stmt.where(Mention.created_at <= date_to)
    if q:
        stmt = stmt.where(Mention.text.ilike(f"%{q}%"))
    stmt = stmt.order_by(Mention.created_at.desc()).limit(limit).offset(offset)
    return list(db.scalars(stmt).all())
