"""Instagram (Meta) connection endpoints: connect, sync comments, reply, disconnect."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..errors import api_error
from ..models import BusinessProfile, Mention, MentionReply, SocialConnection, User, utcnow
from ..schemas.social import (
    ConnectUrlOut,
    InstagramConnectSessionIn,
    InstagramConnectTokenIn,
    InstagramReplyIn,
    InstagramStatusOut,
    ReplySendOut,
    SyncResultOut,
)
from ..services import instagram, instagram_private
from ..services.instagram_sync import send_reply_for, sync_connection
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


def _status_out(connection: SocialConnection | None) -> InstagramStatusOut:
    return InstagramStatusOut(
        configured=instagram.configured(),
        connected=bool(connection and connection.access_token),
        username=connection.username if connection else None,
        account_id=connection.external_account_id if connection else None,
        connected_at=connection.connected_at if connection else None,
    )


def _upsert_connection(
    db: Session,
    business_id: int,
    *,
    access_token: str,
    expires_at: datetime | None,
    account: dict,
) -> SocialConnection:
    """Create or update the business's Instagram connection from a resolved account."""
    connection = _connection(db, business_id)
    if connection is None:
        connection = SocialConnection(business_id=business_id, provider=_PROVIDER)
        db.add(connection)
    connection.external_account_id = account["ig_user_id"]
    connection.username = account.get("username")
    connection.access_token = access_token
    connection.token_expires_at = expires_at

    # Cache the username on the business profile so the UI shows it immediately.
    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.business_id == business_id))
    if profile is not None and not profile.display_name and account.get("username"):
        profile.display_name = account["username"]
    return connection


@router.get("/instagram/status", response_model=InstagramStatusOut)
def instagram_status(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> InstagramStatusOut:
    connection = _connection(db, user.business_id)
    return _status_out(connection)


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


@router.post("/instagram/connect-token", response_model=InstagramStatusOut)
def instagram_connect_token(
    payload: InstagramConnectTokenIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InstagramStatusOut:
    """Connect Instagram with a manually pasted Meta user access token.

    Exchanges the token for a long-lived one, resolves the linked Instagram Business
    Account, and upserts the connection exactly like the OAuth callback — useful while
    the Meta app is still in Development mode and the OAuth dialog is unavailable.
    """
    if not instagram.configured():
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_not_configured",
            "Instagram is not configured on this server.",
        )

    provided = payload.access_token.strip()
    long_lived = instagram.long_lived_token(provided)
    access_token = (long_lived or {}).get("access_token") or provided
    expires_in = (long_lived or {}).get("expires_in")
    expires_at = utcnow() + timedelta(seconds=int(expires_in)) if expires_in else None

    account = instagram.resolve_account(access_token)
    if not account:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_no_account",
            "No Instagram business account was found for that token.",
        )

    connection = _upsert_connection(
        db, user.business_id, access_token=access_token, expires_at=expires_at, account=account
    )
    db.commit()
    db.refresh(connection)
    return _status_out(connection)


@router.post("/instagram/connect-session", response_model=InstagramStatusOut)
def instagram_connect_session(
    payload: InstagramConnectSessionIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InstagramStatusOut:
    """Connect any Instagram account directly (Personal or Business, no Meta).

    Authenticates with an Instagram ``sessionid`` cookie or a username + password
    (with an optional 2FA code), then stores the serialized instagrapi session so
    comment sync and replies run through the private API.
    """
    session_id = (payload.session_id or "").strip()
    username = (payload.username or "").strip()
    password = payload.password or ""

    if session_id:
        user_id, account_username, settings = instagram_private.login_with_session(session_id)
    elif username and password:
        user_id, account_username, settings = instagram_private.login_with_credentials(
            username, password, verification_code=payload.verification_code
        )
    else:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_credentials_required",
            "Provide a session id, or a username and password.",
        )

    account = {"ig_user_id": user_id, "username": account_username}
    connection = _upsert_connection(
        db,
        user.business_id,
        access_token=instagram_private.encode_session(settings),
        expires_at=None,
        account=account,
    )
    db.commit()
    db.refresh(connection)
    return _status_out(connection)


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

    account = instagram.resolve_account(access_token)
    if not account:
        return _redirect("no_account")

    _upsert_connection(
        db, business_id, access_token=access_token, expires_at=expires_at, account=account
    )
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
    if connection and connection.access_token and mention.source == "instagram":
        sent = send_reply_for(connection, mention, payload.message)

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
