"""Instagram (Meta Graph API) OAuth + comment sync/reply.

Credentials are centralized in settings (``META_APP_ID`` / ``META_APP_SECRET`` /
``META_REDIRECT_URI``) so an end user only clicks "Connect Instagram" and never
touches developer settings. Tokens are never logged.

Flow:
  authorize URL -> (user consent) -> callback ``code`` -> short-lived user token
  -> long-lived user token -> page -> Instagram Business Account -> comments.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import httpx
import jwt

from ..config import get_settings

logger = logging.getLogger(__name__)

# Permissions needed to read and answer Instagram comments through a connected
# Facebook Page.
SCOPES = (
    "instagram_basic,instagram_manage_comments,"
    "pages_show_list,pages_read_engagement,business_management"
)
_OAUTH_DIALOG = "https://www.facebook.com/{version}/dialog/oauth"
_GRAPH = "https://graph.facebook.com/{version}"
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
    """The Meta OAuth dialog URL the browser should be sent to, or None."""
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
    # Facebook Login for Business (Unified login) requires the configuration id in the
    # dialog URL; without it Meta shows "Facebook Login is currently unavailable".
    config_id = (settings.meta_login_config_id or "").strip()
    if config_id:
        params["config_id"] = config_id
    return _OAUTH_DIALOG.format(version=settings.meta_graph_version) + "?" + urlencode(params)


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
    """Exchange the callback ``code`` for a short-lived user token."""
    settings = get_settings()
    if not settings.meta_configured:
        return None
    data = _graph(
        "/oauth/access_token",
        client_id=settings.meta_app_id,
        client_secret=settings.meta_app_secret,
        redirect_uri=settings.meta_redirect_uri or "",
        code=code,
    )
    if not data or "access_token" not in data:
        return None
    return data


def long_lived_token(short_token: str) -> dict | None:
    """Exchange a short-lived user token for a long-lived (≈60 day) one."""
    settings = get_settings()
    data = _graph(
        "/oauth/access_token",
        grant_type="fb_exchange_token",
        client_id=settings.meta_app_id,
        client_secret=settings.meta_app_secret,
        fb_exchange_token=short_token,
    )
    return data if data and "access_token" in data else None


def resolve_account(user_token: str) -> dict | None:
    """Find the first Facebook Page + Instagram Business Account for the user.

    Returns ``{"ig_user_id", "username", "page_token"}`` or None.
    """
    accounts = _graph("/me/accounts", access_token=user_token, fields="id,name,access_token")
    pages = (accounts or {}).get("data") or []
    for page in pages:
        page_id = page.get("id")
        page_token = page.get("access_token") or user_token
        if not page_id:
            continue
        page_info = _graph(
            f"/{page_id}", access_token=page_token, fields="instagram_business_account"
        )
        ig = (page_info or {}).get("instagram_business_account") or {}
        ig_id = ig.get("id")
        if not ig_id:
            continue
        profile = _graph(f"/{ig_id}", access_token=page_token, fields="id,username") or {}
        return {
            "ig_user_id": str(ig_id),
            "username": profile.get("username"),
            "page_token": page_token,
        }
    return None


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
