"""Instagram (Meta) connection endpoints: connect, sync comments, reply, disconnect."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..errors import api_error
from ..models import Mention, MentionReply, SocialConnection, User, utcnow
from ..schemas.social import (
    ConnectUrlOut,
    InstagramReplyIn,
    InstagramStatusOut,
    ReplySendOut,
    SyncResultOut,
)
from ..services import instagram
from ..services.instagram_sync import sync_connection
from .deps import get_current_user

router = APIRouter(prefix="/social", tags=["social"])

_PROVIDER = "instagram"


def _connection(db: Session, business_id: int) -> SocialConnection | None:
    return db.scalar(
        select(SocialConnection).where(
            SocialConnection.business_id == business_id,
            SocialConnection.provider == _PROVIDER,
        )
    )


def _redirect(kind: str) -> RedirectResponse:
    """Send the browser back to the SPA settings page with a status flag."""
    base = get_settings().public_base_url.rstrip("/")
    return RedirectResponse(url=f"{base}/settings?instagram={kind}", status_code=status.HTTP_302_FOUND)


@router.get("/instagram/status", response_model=InstagramStatusOut)
def instagram_status(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> InstagramStatusOut:
    connection = _connection(db, user.business_id)
    return InstagramStatusOut(
        configured=instagram.configured(),
        connected=bool(connection and connection.access_token),
        username=connection.username if connection else None,
        account_id=connection.external_account_id if connection else None,
        connected_at=connection.connected_at if connection else None,
    )


@router.get("/instagram/connect", response_model=ConnectUrlOut)
def instagram_connect(user: User = Depends(get_current_user)) -> ConnectUrlOut:
    """Return the Meta OAuth URL for the browser to open."""
    if not instagram.configured():
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_not_configured",
            "Instagram is not configured on this server.",
        )
    url = instagram.oauth_url(instagram.encode_state(user.business_id))
    if not url:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_not_configured",
            "Instagram is not configured on this server.",
        )
    return ConnectUrlOut(url=url)


@router.get("/instagram/callback")
def instagram_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
) -> RedirectResponse:
    """Meta redirects the browser here; we finish OAuth and bounce back to the SPA."""
    if error:
        return _redirect("denied")

    business_id = instagram.decode_state(state or "")
    if business_id is None or not code:
        return _redirect("error")

    token_data = instagram.exchange_code(code)
    if not token_data:
        return _redirect("error")

    long_lived = instagram.long_lived_token(token_data["access_token"])
    access_token = (long_lived or token_data)["access_token"]
    expires_in = (long_lived or token_data).get("expires_in")
    expires_at = (
        utcnow() + timedelta(seconds=int(expires_in)) if expires_in else None
    )

    account = instagram.resolve_account(token_data.get("user_id"), access_token)
    if not account:
        return _redirect("no_account")

    connection = _connection(db, business_id)
    if connection is None:
        connection = SocialConnection(business_id=business_id, provider=_PROVIDER)
        db.add(connection)
    connection.external_account_id = account["ig_user_id"]
    connection.username = account.get("username")
    connection.access_token = access_token
    connection.token_expires_at = expires_at

    # Cache the username on the business profile so the UI shows it immediately.
    from ..models import BusinessProfile

    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.business_id == business_id))
    if profile is not None and not profile.display_name and account.get("username"):
        profile.display_name = account["username"]

    db.commit()
    return _redirect("connected")


@router.post("/instagram/sync", response_model=SyncResultOut)
def instagram_sync(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> SyncResultOut:
    """Pull the account's recent comments into the review inbox."""
    connection = _connection(db, user.business_id)
    if connection is None or not connection.access_token or not connection.external_account_id:
        raise api_error(
            status.HTTP_400_BAD_REQUEST, "instagram_not_connected", "Connect Instagram first."
        )

    outcome = sync_connection(db, connection)
    return SyncResultOut(
        imported=outcome.imported,
        skipped=outcome.skipped,
        auto_replied=outcome.auto_replied,
        pipeline=outcome.pipeline,
    )


@router.post("/instagram/reply", response_model=ReplySendOut)
def instagram_reply(
    payload: InstagramReplyIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReplySendOut:
    """Send a reply to an Instagram comment and record it locally."""
    mention = db.get(Mention, payload.mention_id)
    if mention is None or mention.business_id != user.business_id:
        raise api_error(status.HTTP_404_NOT_FOUND, "mention_not_found", "Mention not found")

    connection = _connection(db, user.business_id)
    sent = False
    if (
        connection
        and connection.access_token
        and mention.source == "instagram"
        and mention.external_id
    ):
        sent = instagram.send_reply(mention.external_id, payload.message, connection.access_token)

    reply = MentionReply(
        business_id=user.business_id,
        mention_id=mention.id,
        text=payload.message,
        tone="friendly",
        channel="instagram",
        sent=sent,
    )
    db.add(reply)
    db.commit()
    db.refresh(reply)
    return ReplySendOut(sent=sent, reply_id=reply.id)


@router.delete("/instagram", status_code=status.HTTP_204_NO_CONTENT)
def instagram_disconnect(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    connection = _connection(db, user.business_id)
    if connection is not None:
        db.delete(connection)
        db.commit()
