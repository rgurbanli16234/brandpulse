"""Shared Instagram comment sync + smart hybrid auto-reply.

Both the on-demand ``POST /social/instagram/sync`` endpoint and the background
worker use :func:`sync_connection` so a business gets exactly the same behaviour
whether a sync is triggered manually or automatically.

Auto-reply policy lives on ``BusinessProfile.auto_reply_mode``:

* ``manual``   — never post automatically; the owner drafts and sends.
* ``positive`` — auto-post to ``positive`` comments (and to simple questions the
  saved Business Info/FAQ can answer); leave the rest for manual review.
* ``auto``     — auto-post to every non-spam comment.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import BusinessProfile, Mention, MentionReply, SocialConnection
from . import instagram, instagram_private
from .pipeline import add_mention, run_pipeline
from .replies import draft_for_mention

logger = logging.getLogger(__name__)

# Openers that usually introduce a question the FAQ can answer. Kept small and
# language-aware (Azerbaijani / Russian / English) — a "?" is the strongest signal.
_QUESTION_OPENERS = (
    "how",
    "what",
    "when",
    "where",
    "why",
    "which",
    "who",
    "can you",
    "do you",
    "is there",
    "are you",
    "could you",
    "would you",
    "necə",
    "nece",
    "nə vaxt",
    "ne vaxt",
    "harada",
    "hansı",
    "hansi",
    "как",
    "kak",
    "когда",
    "kogda",
    "где",
    "gde",
    "почему",
    "pochemu",
    "сколько",
    "skolko",
    "можно",
    "mozhno",
)


@dataclass
class SyncOutcome:
    """Result of syncing one connected account."""

    imported: int
    skipped: int
    auto_replied: int
    pipeline: dict[str, int]


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _looks_like_question(text: str) -> bool:
    low = " ".join((text or "").split()).lower()
    if not low:
        return False
    if "?" in low:
        return True
    return low.startswith(_QUESTION_OPENERS)


def _should_auto_reply(mode: str, mention: Mention, *, has_faq: bool) -> bool:
    """Whether the configured mode wants an automatic reply to this comment."""
    label = mention.sentiment_label or "neutral"
    if label == "spam":
        return False
    if mode == "auto":
        return True
    if mode == "positive":
        return label == "positive" or (has_faq and _looks_like_question(mention.text))
    return False


def fetch_comments_for(connection: SocialConnection) -> list[dict]:
    """Read comments for a connection, using the API its stored token belongs to."""
    token = connection.access_token or ""
    if instagram_private.is_session_token(token):
        return instagram_private.fetch_recent_comments(instagram_private.decode_session(token))
    return instagram.fetch_comments(connection.external_account_id or "", token)


def send_reply_for(connection: SocialConnection, mention: Mention, text: str) -> bool:
    """Post a reply to one mention through the API its connection belongs to."""
    token = connection.access_token or ""
    if not mention.external_id:
        return False
    if instagram_private.is_session_token(token):
        if not mention.url:
            return False
        return instagram_private.reply_to_comment(
            instagram_private.decode_session(token), mention.url, mention.external_id, text
        )
    return instagram.send_reply(mention.external_id, text, token)


def apply_auto_replies(
    db: Session,
    business_id: int,
    mentions: list[Mention],
    connection: SocialConnection | None,
) -> int:
    """Auto-post Groq replies to freshly synced comments per the business mode.

    Returns the number of replies actually posted to Instagram. A failed post is
    skipped (no reply row) so the mention stays "unreplied" for manual review.
    """
    if connection is None or not connection.access_token:
        return 0

    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.business_id == business_id))
    mode = (profile.auto_reply_mode if profile else None) or "manual"
    if mode == "manual":
        return 0

    has_faq = bool(profile and (profile.info_faq or "").strip())
    sent = 0
    for mention in mentions:
        if mention.source != "instagram" or not mention.external_id:
            continue
        if not _should_auto_reply(mode, mention, has_faq=has_faq):
            continue
        text, _generated_by = draft_for_mention(db, business_id, mention)
        if not text:
            continue
        if not send_reply_for(connection, mention, text):
            continue
        db.add(
            MentionReply(
                business_id=business_id,
                mention_id=mention.id,
                text=text,
                tone=(profile.reply_style if profile else "friendly"),
                channel="instagram",
                sent=True,
                auto_sent=True,
            )
        )
        sent += 1

    if sent:
        db.commit()
    return sent


def sync_connection(db: Session, connection: SocialConnection) -> SyncOutcome:
    """Pull new comments for one connection, analyze them and auto-reply per mode."""
    settings = get_settings()
    comments = fetch_comments_for(connection)
    limit = settings.limit_mentions_per_business
    current = int(
        db.scalar(
            select(func.count())
            .select_from(Mention)
            .where(Mention.business_id == connection.business_id)
        )
        or 0
    )

    imported = 0
    skipped = 0
    new_mentions: list[Mention] = []
    for comment in comments:
        if current + imported >= limit:
            break
        mention = add_mention(
            db,
            connection.business_id,
            text=comment["text"],
            source="instagram",
            author=comment.get("username"),
            url=comment.get("permalink"),
            created_at=_parse_dt(comment.get("timestamp")),
            external_id=comment.get("id"),
        )
        if mention is None:
            skipped += 1
        else:
            imported += 1
            new_mentions.append(mention)

    pipeline = run_pipeline(db, connection.business_id)
    auto_replied = apply_auto_replies(db, connection.business_id, new_mentions, connection)
    return SyncOutcome(
        imported=imported, skipped=skipped, auto_replied=auto_replied, pipeline=pipeline
    )
