"""Business profile endpoints (info / FAQ + preferred reply tone)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Business, BusinessProfile, User
from ..schemas.business import BusinessProfileIn, BusinessProfileOut
from .deps import get_current_user

router = APIRouter(prefix="/business", tags=["business"])


def _load(db: Session, business_id: int) -> tuple[Business | None, BusinessProfile | None]:
    business = db.get(Business, business_id)
    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.business_id == business_id))
    return business, profile


def _to_out(business: Business | None, profile: BusinessProfile | None) -> BusinessProfileOut:
    return BusinessProfileOut(
        business_name=(business.name if business else "") or "",
        display_name=profile.display_name if profile else None,
        info_faq=profile.info_faq if profile else None,
        reply_style=(profile.reply_style if profile else "friendly"),  # type: ignore[arg-type]
        auto_reply_mode=(profile.auto_reply_mode if profile else "manual"),  # type: ignore[arg-type]
    )


@router.get("/profile", response_model=BusinessProfileOut)
def get_profile(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> BusinessProfileOut:
    business, profile = _load(db, user.business_id)
    return _to_out(business, profile)


@router.put("/profile", response_model=BusinessProfileOut)
def update_profile(
    payload: BusinessProfileIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BusinessProfileOut:
    business, profile = _load(db, user.business_id)
    if profile is None:
        profile = BusinessProfile(business_id=user.business_id)
        db.add(profile)
    profile.display_name = (payload.display_name or "").strip() or None
    profile.info_faq = (payload.info_faq or "").strip() or None
    profile.reply_style = payload.reply_style
    profile.auto_reply_mode = payload.auto_reply_mode
    db.commit()
    db.refresh(profile)
    return _to_out(business, profile)
