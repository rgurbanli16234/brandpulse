"""Reply endpoints: draft (AI / template), regenerate via draft, and send."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import api_error
from ..models import BusinessProfile, Mention, MentionReply, SocialConnection, User
from ..schemas.reply import ReplyDraftIn, ReplyDraftOut, ReplyOut, ReplySendIn, ReplySendOut
from ..services import instagram
from ..services.replies import draft_for_mention
from .deps import get_current_user

router = APIRouter(prefix="/replies", tags=["replies"])


def _get_mention(db: Session, user: User, mention_id: int) -> Mention:
    mention = db.get(Mention, mention_id)
    if mention is None or mention.business_id != user.business_id:
        raise api_error(status.HTTP_404_NOT_FOUND, "mention_not_found", "Mention not found")
    return mention


@router.post("/draft", response_model=ReplyDraftOut)
def draft_reply(
    payload: ReplyDraftIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReplyDraftOut:
    """Generate a reply draft for one mention (not stored)."""
    mention = _get_mention(db, user, payload.mention_id)
    text, generated_by = draft_for_mention(
        db, user.business_id, mention, tone=payload.tone, winback=payload.winback
    )
    tone = payload.tone
    if tone is None:
        profile = db.scalar(
            select(BusinessProfile).where(BusinessProfile.business_id == user.business_id)
        )
        tone = (profile.reply_style if profile else "friendly")  # type: ignore[assignment]
    return ReplyDraftOut(
        mention_id=mention.id, text=text, tone=tone or "friendly", generated_by=generated_by
    )


@router.post("/send", response_model=ReplySendOut)
def send_reply(
    payload: ReplySendIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReplySendOut:
    """Store the (possibly edited) reply and push it to Instagram when possible."""
    mention = _get_mention(db, user, payload.mention_id)

    connection = db.scalar(
        select(SocialConnection).where(
            SocialConnection.business_id == user.business_id,
            SocialConnection.provider == "instagram",
        )
    )
    sent = False
    if (
        connection
        and connection.access_token
        and mention.source == "instagram"
        and mention.external_id
    ):
        sent = instagram.send_reply(mention.external_id, payload.text, connection.access_token)

    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.business_id == user.business_id))
    reply = MentionReply(
        business_id=user.business_id,
        mention_id=mention.id,
        text=payload.text,
        tone=(profile.reply_style if profile else "friendly"),
        channel="instagram" if sent else "app",
        sent=sent,
    )
    db.add(reply)
    db.commit()
    db.refresh(reply)
    return ReplySendOut(sent=sent, reply=ReplyOut.model_validate(reply))
