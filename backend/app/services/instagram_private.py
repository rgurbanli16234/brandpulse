"""Instagram Private API integration (via ``instagrapi``).

The Meta Graph API flow in :mod:`instagram` needs a Facebook Page, an Instagram
*Business* account and Meta App Review. This module is the alternative: it talks to
Instagram directly with a logged-in session, so a business can connect **any**
Instagram account — Personal or Business — and sync comments / post replies.

The serialized ``instagrapi`` session (``Client.get_settings()``) is stored in the
existing ``SocialConnection.access_token`` column, prefixed with
:data:`SESSION_PREFIX`. The sync and reply services check that prefix to decide which
API an account uses, so both paths coexist.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import status

from ..config import get_settings
from ..errors import api_error

logger = logging.getLogger(__name__)

# Marks a stored token as an instagrapi session payload (vs. a Meta Graph token).
SESSION_PREFIX = "ig_session:"
# How many of the account's most recent posts are polled per sync.
DEFAULT_LIMIT_POSTS = 10
# Upper bound on comments collected in a single sync (mirrors the Meta path).
MAX_COMMENTS = 100

# The Android hardware a fresh client reports. The app version triple
# (``app_version`` / ``version_code`` / ``bloks_versioning_id``) is *not* pinned
# here — it is read from instagrapi's own ``config`` at call time so the
# fingerprint tracks the installed library. A hand-pinned app version is exactly
# what drifts stale and makes Instagram answer a login with
# ``ClientNeedsUpgradeError`` ("upgrade your app to log in").
_DEVICE_HARDWARE: dict[str, Any] = {
    "android_version": 34,
    "android_release": "14",
    "dpi": "480dpi",
    "resolution": "1344x2992",
    "manufacturer": "Google/google",
    "device": "husky",
    "model": "Pixel 8 Pro",
    "cpu": "husky",
}

# Last-resort app profile, only used when instagrapi's ``config`` cannot be read
# (dependency missing or stubbed out). Mirrors the newest release the pinned
# instagrapi ships with, so the fallback is modern rather than ancient.
_FALLBACK_APP_PROFILE: dict[str, Any] = {
    "app_version": "449.0.0.52.84",
    "version_code": "1079242191",
    "bloks_versioning_id": "799db3e387d7a21a19c72918b8698b6cd28a1516ade363792c100ed45a0f9f0b",
}


def _device_settings() -> dict[str, Any]:
    """A current Android device fingerprint for a login.

    Instagram rejects logins whose reported app version is out of date with
    ``ClientNeedsUpgradeError``. Reading the app profile from instagrapi's own
    ``config`` keeps ``app_version`` / ``version_code`` / ``bloks_versioning_id``
    in step with the installed library, so the client always advertises a release
    Instagram still supports (and the ``user_agent`` instagrapi derives from it
    matches).
    """
    device = dict(_DEVICE_HARDWARE)
    try:
        from instagrapi import config as ig_config
    except ImportError:  # optional dependency missing / stubbed out in tests
        device.update(_FALLBACK_APP_PROFILE)
        return device
    device.update(getattr(ig_config, "DEVICE_SETTINGS", {}))
    app_profile = getattr(ig_config, "APP_SETTINGS", {}).get(
        getattr(ig_config, "DEFAULT_APP_VERSION", None)
    )
    device.update(app_profile or _FALLBACK_APP_PROFILE)
    return device


def _exc_detail(exc: BaseException) -> str:
    """The exact exception class name plus its raw message, for surfacing to users."""
    return f"{type(exc).__name__}: {exc}"


def _apply_device_settings(cl: Any) -> None:
    """Seed ``cl`` with a realistic, current Android device fingerprint before login.

    The login helpers call this on every fresh client so a password / session id
    login looks like the official Android app (current device and app version,
    locale, freshly generated device ids) instead of a blank or stale fingerprint —
    one of the main reasons Instagram answers a login with a security checkpoint or
    ``ClientNeedsUpgradeError``. instagrapi derives the ``user_agent`` from
    ``device_settings``, so the shipped fingerprint and the user agent agree.
    """
    cl.set_settings({"device_settings": _device_settings(), "locale": "en_US"})


def _apply_proxy(cl: Any) -> None:
    """Route ``cl`` through INSTAGRAM_PROXY_URL when one is configured.

    Instagram aggressively challenges logins and API calls that come from data
    centre IPs, so operators can point the private-API traffic at a residential
    proxy. Unset -> nothing happens and the client talks to Instagram directly.
    """
    proxy = get_settings().effective_instagram_proxy
    if proxy:
        cl.set_proxy(proxy)


def _client() -> Any:
    """A fresh instagrapi ``Client``, proxied when INSTAGRAM_PROXY_URL is set.

    Imported lazily so the Meta Graph API path keeps working even if the optional
    private-API dependency is unavailable.
    """
    from instagrapi import Client

    cl = Client()
    _apply_device_settings(cl)
    _apply_proxy(cl)
    return cl


def is_session_token(token: str | None) -> bool:
    """True when ``token`` is an instagrapi session payload (not a Meta token)."""
    return bool(token) and token.startswith(SESSION_PREFIX)


def encode_session(settings_dict: dict) -> str:
    """Serialize instagrapi session settings into the stored token string."""
    return SESSION_PREFIX + json.dumps(settings_dict)


def decode_session(token: str) -> dict:
    """Parse a stored ``ig_session:`` token back into instagrapi settings."""
    return json.loads(token[len(SESSION_PREFIX) :])


def login_with_session(session_id: str) -> tuple[str, str, dict]:
    """Log in with an Instagram ``sessionid`` cookie.

    Returns ``(user_id, username, settings)`` where ``settings`` is the session to
    persist. Raises a 400 ``api_error`` when Instagram rejects the cookie.
    """
    cl = _client()
    try:
        cl.login_by_sessionid(session_id.strip())
        account = cl.account_info()
    except Exception as exc:  # invalid cookie / network / API rejection
        logger.warning("Instagram session login failed (%s).", type(exc).__name__)
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_session_invalid",
            "Instagram rejected that session id. Make sure it is fresh and you are still "
            f"logged in on instagram.com. ({_exc_detail(exc)})",
        ) from exc
    return str(account.pk), account.username, cl.get_settings()


def login_with_credentials(
    username: str, password: str, verification_code: str | None = None
) -> tuple[str, str, dict]:
    """Log in with a username and password (plus an optional 2FA code).

    Raises a 400 ``api_error`` with a clear message for the two-factor and challenge
    cases so the UI can tell the user what to do next.
    """
    from instagrapi.exceptions import (
        BadPassword,
        ChallengeRequired,
        ClientNeedsUpgradeError,
        PleaseWaitFewMinutes,
        TwoFactorRequired,
    )

    cl = _client()
    try:
        cl.login(username.strip(), password, verification_code=(verification_code or "").strip())
    except ClientNeedsUpgradeError as exc:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_client_outdated",
            "Instagram rejected this login because the app version we report is out of "
            "date. Update the instagrapi dependency (or the pinned device settings) to a "
            f"current release. ({_exc_detail(exc)})",
        ) from exc
    except TwoFactorRequired as exc:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_2fa_required",
            "Instagram asked for a two-factor verification code. Enter the code and try "
            f"again. ({_exc_detail(exc)})",
        ) from exc
    except ChallengeRequired as exc:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_challenge_required",
            "Instagram flagged this login for a security check — the \"This Was Me\" "
            "prompt in the Instagram app. Confirm the login in the app, then try again, "
            f"or connect with a session id instead. ({_exc_detail(exc)})",
        ) from exc
    except PleaseWaitFewMinutes as exc:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_login_failed",
            "Instagram asked us to wait a few minutes before trying again. "
            f"({_exc_detail(exc)})",
        ) from exc
    except BadPassword as exc:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_login_failed",
            f"Instagram rejected that username or password. ({_exc_detail(exc)})",
        ) from exc
    except Exception as exc:
        logger.warning("Instagram credential login failed (%s).", type(exc).__name__)
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_login_failed",
            f"Instagram login failed. ({_exc_detail(exc)})",
        ) from exc
    account = cl.account_info()
    return str(account.pk), account.username, cl.get_settings()


def _restore(settings_dict: dict) -> Any:
    """Build a Client and restore a previously serialized session into it.

    The proxy is (re)applied after ``set_settings`` so restored clients used for
    fetching comments and posting replies take the same egress path as login.
    """
    cl = _client()
    cl.set_settings(settings_dict)
    _apply_proxy(cl)
    return cl


def _media_pk(cl: Any, media_id: str) -> str:
    """Resolve a numeric media pk from a pk, a shortcode or a permalink URL."""
    value = str(media_id or "").strip()
    if value.isdigit():
        return value
    return cl.media_pk_from_url(value)


def fetch_recent_comments(
    settings_dict: dict, limit_posts: int = DEFAULT_LIMIT_POSTS
) -> list[dict]:
    """Read recent comments across the account's most recent posts.

    Each item matches the structure the Meta path returns and SentrioPulse stores:
    ``{"id", "text", "username", "timestamp", "media_id", "permalink"}``.
    """
    cl = _restore(settings_dict)
    user_id = cl.user_id
    if not user_id:
        user_id = int(cl.account_info().pk)

    out: list[dict] = []
    try:
        medias = cl.user_medias_v1(user_id, amount=limit_posts)
    except Exception as exc:
        logger.warning("Instagram media fetch failed (%s).", type(exc).__name__)
        return out

    for media in medias[:limit_posts]:
        media_pk = str(media.pk)
        api_media_id = getattr(media, "id", None) or media_pk
        permalink = f"https://www.instagram.com/p/{media.code}/"
        try:
            comments = cl.media_comments(api_media_id, amount=MAX_COMMENTS)
        except Exception as exc:
            logger.warning("Instagram comment fetch failed (%s).", type(exc).__name__)
            continue
        for comment in comments:
            text = " ".join(str(comment.text or "").split())
            if not text:
                continue
            created = comment.created_at_utc
            out.append(
                {
                    "id": str(comment.pk),
                    "text": text,
                    "username": comment.user.username if comment.user else None,
                    "timestamp": created.isoformat() if created else None,
                    "media_id": media_pk,
                    "permalink": permalink,
                }
            )
            if len(out) >= MAX_COMMENTS:
                return out
    return out


def reply_to_comment(settings_dict: dict, media_id: str, comment_id: str, text: str) -> bool:
    """Post a reply to a comment. Returns True on success, False on any failure."""
    cl = _restore(settings_dict)
    try:
        media_pk = _media_pk(cl, media_id)
        cl.media_comment(media_pk, text, replied_to_comment_id=int(comment_id))
        return True
    except Exception as exc:
        logger.warning("Instagram private reply failed (%s).", type(exc).__name__)
        return False
