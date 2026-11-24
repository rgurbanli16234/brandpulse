"""Demo seeding endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..errors import api_error
from ..models import Mention, User
from ..seed import generate_mentions
from ..services.ingest_guard import IngestBusyError, exclusive_ingest
from ..services.pipeline import add_mention, run_pipeline
from .deps import get_current_user

router = APIRouter(prefix="/demo", tags=["demo"])

_BUSY_MESSAGE = "Another import is running right now. Please try again in a moment."


@router.post("/seed")
def seed_demo(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Generate ~300 EN/AZ/RU mentions (with clusters + a spike) and run the pipeline."""
    try:
        with exclusive_ingest():
            return _seed_demo(db, user)
    except IngestBusyError:
        raise api_error(status.HTTP_409_CONFLICT, "ingest_busy", _BUSY_MESSAGE) from None


def _seed_demo(db: Session, user: User) -> dict:
    limit = get_settings().limit_mentions_per_business
    current = int(
        db.scalar(
            select(func.count()).select_from(Mention).where(Mention.business_id == user.business_id)
        )
        or 0
    )
    if current >= limit:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "mention_limit_reached",
            f"This business has reached the {limit} mention limit "
            f"({current} stored). Delete some mentions before seeding demo data.",
        )

    rows = generate_mentions()
    created = 0
    for row in rows:
        if current + created >= limit:
            break
        mention = add_mention(
            db,
            user.business_id,
            text=row["text"],
            source="demo",
            author=row["author"],
            author_followers=row["author_followers"],
            url=row["url"],
            created_at=row["created_at"],
            engagement=row["engagement"],
            external_id=row["external_id"],
            language=row["language"],
        )
        if mention is not None:
            created += 1

    pipeline = run_pipeline(db, user.business_id)
    return {"mentions_created": created, "mentions_generated": len(rows), "pipeline": pipeline}
