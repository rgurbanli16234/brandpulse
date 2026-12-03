"""Instagram Business Login OAuth + comment sync/reply.

Uses Instagram Business Login directly (the Instagram API with Instagram Login), so
the flow works on mobile browsers without a Facebook Page linkage or ``config_id``.
Credentials are centralized in settings (``META_APP_ID`` / ``META_APP_SECRET`` /
``META_REDIRECT_URI``) so an end user only clicks "Connect Instagram". Tokens are
never logged.

Flow:
  authorize URL (api.instagram.com/oauth/authorize)
    -> (user consent) -> callback ``code``
    -> short-lived token (api.instagram.com/oauth/access_token)
    -> long-lived token (graph.instagram.com/access_token)
    -> Instagram account (graph.instagram.com/me) -> comments.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import httpx
import jwt

from ..config import get_settings

logger = logging.getLogger(__name__)

# Permissions needed to read the profile and read/answer Instagram comments.
SCOPES = "instagram_business_basic,instagram_business_manage_comments"
_OAUTH_DIALOG = "https://api.instagram.com/oauth/authorize"
_TOKEN_URL = "https://api.instagram.com/oauth/access_token"
_LONG_LIVED_URL = "https://graph.instagram.com/access_token"
_GRAPH = "https://graph.instagram.com/{version}"
_STATE_PURPOSE = "instagram_oauth"
_STATE_TTL_MINUTES = 15


def configured() -> bool:
    """True when the centralized Meta app credentials are present."""
    return get_settings().meta_configured


def encode_state(business_id: int) -> str:
    """A short-lived signed state embedding the business, to prevent CSRF."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "purpose": _STATE_PURPOSE,
            "business_id": business_id,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=_STATE_TTL_MINUTES)).timestamp()),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def decode_state(state: str) -> int | None:
    """Return the business_id from a valid state token, else None."""
    settings = get_settings()
    try:
        payload = jwt.decode(state, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None
    if payload.get("purpose") != _STATE_PURPOSE:
        return None
    try:
        return int(payload["business_id"])
    except (KeyError, TypeError, ValueError):
        return None


def oauth_url(state: str) -> str | None:
    """The Instagram Business Login dialog URL the browser should be sent to, or None.

    Uses the direct Instagram login (``api.instagram.com/oauth/authorize``) so the flow
    works on mobile browsers without a Facebook Page linkage or a ``config_id``.
    """
    settings = get_settings()
    if not settings.meta_configured:
        return None
    from urllib.parse import urlencode

    params = {
        "client_id": settings.meta_app_id,
        "redirect_uri": settings.meta_redirect_uri or "",
        "state": state,
        "response_type": "code",
        "scope": SCOPES,
    }
    return _OAUTH_DIALOG + "?" + urlencode(params)


def _graph(path: str, **params: object) -> dict | None:
    """GET a Graph API path. Returns the parsed JSON or None on any failure."""
    settings = get_settings()
    url = _GRAPH.format(version=settings.meta_graph_version) + path
    try:
        response = httpx.get(url, params=params, timeout=settings.groq_timeout_seconds)
        response.raise_for_status()
        return response.json()
    except Exception as exc:  # network / auth / API error
        logger.warning("Instagram Graph GET failed (%s).", type(exc).__name__)
        return None


def _graph_post(path: str, **params: object) -> dict | None:
    settings = get_settings()
    url = _GRAPH.format(version=settings.meta_graph_version) + path
    try:
        response = httpx.post(url, data=params, timeout=settings.groq_timeout_seconds)
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        logger.warning("Instagram Graph POST failed (%s).", type(exc).__name__)
        return None


def exchange_code(code: str) -> dict | None:
    """Exchange the callback ``code`` for a short-lived Instagram user token.

    POSTs form-encoded to ``api.instagram.com/oauth/access_token``. The response holds
    the ``access_token`` and the Instagram ``user_id``.
    """
    settings = get_settings()
    if not settings.meta_configured:
        return None
    data = {
        "client_id": settings.meta_app_id,
        "client_secret": settings.meta_app_secret,
        "grant_type": "authorization_code",
        "redirect_uri": settings.meta_redirect_uri or "",
        "code": code,
    }
    try:
        response = httpx.post(
            _TOKEN_URL, data=data, timeout=settings.groq_timeout_seconds
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:  # network / auth / API error
        logger.warning("Instagram token exchange failed (%s).", type(exc).__name__)
        return None
    if not payload or "access_token" not in payload:
        return None
    return payload


def long_lived_token(short_token: str) -> dict | None:
    """Exchange a short-lived token for a long-lived (≈60 day) Instagram token."""
    settings = get_settings()
    try:
        response = httpx.get(
            _LONG_LIVED_URL,
            params={
                "grant_type": "ig_exchange_token",
                "client_secret": settings.meta_app_secret,
                "access_token": short_token,
            },
            timeout=settings.groq_timeout_seconds,
        )
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:  # network / auth / API error
        logger.warning("Instagram long-lived token exchange failed (%s).", type(exc).__name__)
        return None
    return data if data and "access_token" in data else None


def resolve_account(user_id: str | None, user_token: str) -> dict | None:
    """Resolve the connected Instagram account from the token.

    With Instagram Business Login there is no Facebook Page lookup; the account is the
    Instagram user itself (``graph.instagram.com/me``). Returns ``{"ig_user_id",
    "username"}`` or None.
    """
    profile = _graph("/me", access_token=user_token, fields="id,username")
    ig_id = str((profile or {}).get("id") or user_id or "")
    if not ig_id:
        return None
    return {"ig_user_id": ig_id, "username": (profile or {}).get("username")}


def fetch_comments(
    ig_user_id: str, token: str, *, max_media: int = 10, max_comments: int = 100
) -> list[dict]:
    """Read recent comments across the account's recent media.

    Each item: ``{"id", "text", "username", "timestamp", "media_id", "permalink"}``.
    """
    media = _graph(
        f"/{ig_user_id}/media",
        access_token=token,
        fields="id,permalink,timestamp",
        limit=max_media,
    )
    out: list[dict] = []
    for item in (media or {}).get("data") or []:
        media_id = item.get("id")
        if not media_id:
            continue
        comments = _graph(
            f"/{media_id}/comments",
            access_token=token,
            fields="id,text,username,timestamp",
            limit=50,
        )
        for comment in (comments or {}).get("data") or []:
            text = " ".join(str(comment.get("text") or "").split())
            if not text:
                continue
            out.append(
                {
                    "id": str(comment.get("id")),
                    "text": text,
                    "username": comment.get("username"),
                    "timestamp": comment.get("timestamp"),
                    "media_id": str(media_id),
                    "permalink": item.get("permalink"),
                }
            )
            if len(out) >= max_comments:
                return out
    return out


def send_reply(comment_id: str, message: str, token: str) -> bool:
    """Post a public reply to an Instagram comment: ``POST /{comment-id}/replies``."""
    result = _graph_post(f"/{comment_id}/replies", access_token=token, message=message)
    return bool(result and (result.get("id") or result.get("success")))
