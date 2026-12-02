"""Business profile (info / FAQ + reply tone) schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ReplyStyle = Literal["friendly", "formal", "short"]

# How Instagram comments are answered during sync:
#   manual   — AI drafts only; the owner clicks "Send Reply" (default).
#   positive — auto-post to positive comments (and simple FAQ questions); the rest wait.
#   auto     — auto-post to every non-spam comment.
AutoReplyMode = Literal["manual", "positive", "auto"]


class BusinessProfileOut(BaseModel):
    business_name: str
    display_name: str | None = None
    info_faq: str | None = None
    reply_style: ReplyStyle = "friendly"
    auto_reply_mode: AutoReplyMode = "manual"


class BusinessProfileIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)
    info_faq: str | None = Field(default=None, max_length=4000)
    reply_style: ReplyStyle = "friendly"
    auto_reply_mode: AutoReplyMode = "manual"
