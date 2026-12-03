"""Instagram / social connection schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class InstagramStatusOut(BaseModel):
    configured: bool
    connected: bool
    username: str | None = None
    account_id: str | None = None
    connected_at: datetime | None = None


class ConnectUrlOut(BaseModel):
    url: str


class InstagramConnectTokenIn(BaseModel):
    """A manually pasted Meta user access token (short- or long-lived)."""

    access_token: str = Field(min_length=1)


class InstagramConnectSessionIn(BaseModel):
    """Connect a Personal/Business Instagram account directly (no Meta).

    Provide either ``session_id`` (an Instagram ``sessionid`` cookie) or a
    ``username`` + ``password`` pair (optionally with a 2FA ``verification_code``).
    """

    session_id: str | None = None
    username: str | None = None
    password: str | None = None
    verification_code: str | None = None


class SyncResultOut(BaseModel):
    imported: int
    skipped: int
    auto_replied: int = 0
    pipeline: dict[str, int]


class InstagramReplyIn(BaseModel):
    mention_id: int
    message: str = Field(min_length=1, max_length=2200)


class ReplySendOut(BaseModel):
    sent: bool
    reply_id: int | None = None
