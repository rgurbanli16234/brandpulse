"""Reply drafting / sending schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ReplyTone = Literal["friendly", "formal", "short"]


class ReplyDraftIn(BaseModel):
    mention_id: int
    tone: ReplyTone | None = None
    # When true the draft is a warm customer-retention (win-back) apology.
    winback: bool = False


class ReplyDraftOut(BaseModel):
    mention_id: int
    text: str
    tone: str
    generated_by: str  # "ai" | "template"


class ReplySendIn(BaseModel):
    mention_id: int
    text: str = Field(min_length=1, max_length=2200)


class ReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    mention_id: int
    text: str
    tone: str
    channel: str
    sent: bool
    created_at: datetime


class ReplySendOut(BaseModel):
    sent: bool
    reply: ReplyOut
