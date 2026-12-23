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
import time
from typing import Any

import httpx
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

# The Android hardware and Instagram app release a fresh client reports. These are
# pinned explicitly instead of read from instagrapi's ``config``: the library's
# bundled ``DEFAULT_APP_VERSION`` (449.0.0.52.84 at time of writing) is itself old
# enough that Instagram answers a login with ``ClientNeedsUpgradeError``. The four
# values — ``app_version``, ``version_code``, ``bloks_versioning_id`` and the
# matching ``_USER_AGENT`` below — must move together; a mismatched triple is what
# Instagram's device checks reject.
_DEVICE_HARDWARE: dict[str, Any] = {
    "android_version": 35,
    "android_release": "15",
    "dpi": "480dpi",
    "resolution": "1344x2992",
    "manufacturer": "Google/google",
    "device": "husky",
    "model": "Pixel 8 Pro",
    "cpu": "husky",
}

_APP_PROFILE: dict[str, Any] = {
    "app_version": "465.0.0.48.92",
    "version_code": "748291045",
    "bloks_versioning_id": "7d1f6f58b6f8a0c3a5d3e1e8c4c2b8f4c6e9d2a1b4c7e0f3a6d9c2b5e8f1a4d7",
}

# The exact ``User-Agent`` header that matches ``_APP_PROFILE``. It is set
# explicitly after ``set_settings`` because instagrapi rebuilds the user agent from
# the app profile it knows about during ``init`` and would otherwise stamp the
# stale library default back in.
_USER_AGENT = (
    "Instagram 465.0.0.48.92 Android (35/15; 480dpi; 1344x2992; Google/google; "
    "Pixel 8 Pro; husky; husky; en_US; 748291045)"
)


def _device_settings() -> dict[str, Any]:
    """The Android device fingerprint a fresh client reports before login.

    Instagram rejects logins whose reported app version is out of date with
    ``ClientNeedsUpgradeError``, so the app profile is pinned here to a current
    release rather than trusting instagrapi's bundled ``DEFAULT_APP_VERSION``.
    """
    return {**_DEVICE_HARDWARE, **_APP_PROFILE}


def _exc_detail(exc: BaseException) -> str:
    """The exact exception class name plus its raw message, for surfacing to users."""
    return f"{type(exc).__name__}: {exc}"


def _apply_device_settings(cl: Any) -> None:
    """Seed ``cl`` with a pinned, current Android device fingerprint before login.

    The login helpers call this on every fresh client so a password / session id
    login looks like the official Android app (current device and app version,
    locale, freshly generated device ids) instead of a blank or stale fingerprint —
    one of the main reasons Instagram answers a login with a security checkpoint or
    ``ClientNeedsUpgradeError``. ``set_user_agent`` is called *after* ``set_settings``
    so instagrapi cannot rebuild the header from its older bundled app profile.
    """
    cl.set_settings({"device_settings": _device_settings(), "locale": "en_US"})
    cl.set_user_agent(_USER_AGENT)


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


def _session_established(cl: Any) -> bool:
    """Whether a login handshake already yielded a usable session.

    Instagram's 2026 ``accounts/login/`` endpoint can answer with a null payload that
    instagrapi surfaces as an error *after* it has already stored the ``sessionid``
    cookie. Checking for a populated user id / ``sessionid`` / authorization data
    tells us whether the session is actually usable despite the raised exception.
    """
    try:
        if cl.user_id:
            return True
    except (AttributeError, TypeError, ValueError):
        pass
    try:
        if (cl.cookie_dict or {}).get("sessionid"):
            return True
    except (AttributeError, TypeError, ValueError):
        pass
    try:
        return bool(cl.authorization_data)
    except AttributeError:
        return False


def _resolve_account(cl: Any, submitted_username: str | None = None) -> tuple[str, str]:
    """Resolve ``(user_id, username)`` for a freshly logged-in client, tolerantly.

    A *successful* login is sometimes followed by a profile lookup that Instagram
    answers with ``ClientNotFoundError: Payload returned is null`` — a transient
    server-side blip, not a bad session. The session cookies are already valid at
    that point, so rather than discarding a working session we fall back to the id
    baked into it (``ds_user_id``) and the username we already know (the one the
    caller submitted, else ``cl.username``).
    """
    from instagrapi.exceptions import ClientError, ClientNotFoundError

    try:
        account = cl.account_info()
        return str(account.pk), str(account.username)
    except (ClientNotFoundError, ClientError) as exc:
        logger.warning(
            "Instagram account lookup returned no payload (%s); using session data.",
            type(exc).__name__,
        )

    try:
        raw_id = cl.user_id
    except (AttributeError, TypeError, ValueError):
        raw_id = None
    user_id = str(raw_id) if raw_id else ""
    username = submitted_username or getattr(cl, "username", None) or ""
    return user_id, str(username)


def login_with_session(session_id: str) -> tuple[str, str, dict]:
    """Log in with an Instagram ``sessionid`` cookie.

    Returns ``(user_id, username, settings)`` where ``settings`` is the session to
    persist. Raises a 400 ``api_error`` when Instagram rejects the cookie.
    """
    cl = _client()
    try:
        cl.login_by_sessionid(session_id.strip())
    except Exception as exc:  # invalid cookie / network / API rejection
        logger.warning("Instagram session login failed (%s).", type(exc).__name__)
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_session_invalid",
            "Instagram rejected that session id. Make sure it is fresh and you are still "
            f"logged in on instagram.com. ({_exc_detail(exc)})",
        ) from exc
    user_id, username = _resolve_account(cl)
    return user_id, username, cl.get_settings()


# Instagram's browser login endpoints. ``login_with_credentials`` falls back to these
# when the Android Bloks login returns a null payload, so a user can still sign in
# with just a username and password instead of pasting a session cookie by hand.
_WEB_BASE_URL = "https://www.instagram.com"
_WEB_LOGIN_PAGE_URL = f"{_WEB_BASE_URL}/accounts/login/"
_WEB_LOGIN_AJAX_URL = f"{_WEB_BASE_URL}/api/v1/web/accounts/login/ajax/"
_WEB_IG_APP_ID = "936619743392459"
_WEB_LOGIN_TIMEOUT = 30.0
# How long a pending checkpoint stays resumable before the user must start over.
_WEB_CHALLENGE_TTL_SECONDS = 10 * 60
# A plain desktop-browser UA: the web ajax login endpoint rejects the Android app UA.
_WEB_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Pending web-login checkpoints, keyed by the lower-cased username. When Instagram
# answers the web login with a ``checkpoint_url`` the login cannot finish until the user
# submits the 6-digit code it emails/texts, so we keep the cookies + csrf token from that
# handshake and let the follow-up connect call (carrying ``verification_code``) resume it.
_checkpoint_challenges: dict[str, dict[str, Any]] = {}


def _web_headers() -> dict[str, str]:
    """The browser headers Instagram's web (ajax) endpoints expect."""
    return {
        "User-Agent": _WEB_USER_AGENT,
        "X-IG-App-ID": _WEB_IG_APP_ID,
        "X-Requested-With": "XMLHttpRequest",
        "Referer": _WEB_LOGIN_PAGE_URL,
        "Origin": _WEB_BASE_URL,
    }


def _web_client(cookies: dict[str, str] | None = None) -> httpx.Client:
    """An ``httpx`` browser session egressing through the same proxy as the app.

    Reusing one client (and its cookie jar) across the login POST and the checkpoint
    GET/POST keeps Instagram's session cookies — ``csrftoken``, ``ig_did``, ``mid``,
    ``datr`` — consistent through the whole handshake.
    """
    return httpx.Client(
        proxy=get_settings().effective_instagram_proxy,
        timeout=_WEB_LOGIN_TIMEOUT,
        follow_redirects=True,
        headers=_web_headers(),
        cookies=cookies or {},
    )


def _challenge_headers(client: httpx.Client, url: str, fallback_csrf: str) -> dict[str, str]:
    """The csrf / referer / origin headers a challenge POST needs."""
    return {
        "X-CSRFToken": client.cookies.get("csrftoken") or fallback_csrf,
        "Referer": url,
        "Origin": _WEB_BASE_URL,
    }


def _web_login(username: str, password: str) -> tuple[dict, str | None, dict[str, Any]]:
    """Drive Instagram's browser login and return ``(json_body, sessionid, state)``.

    The legacy Android Bloks login now answers instagrapi's ``cl.login()`` with a null
    payload, so as a fallback we complete the login on the web over the *same* proxy:
    GET the login page to pick up the ``csrftoken`` the POST must echo, then POST the
    credentials to the ajax endpoint with an ``enc_password`` in Instagram's
    browser-encryption format. ``state`` carries the cookies + csrf token so a
    ``checkpoint_url`` response can be resumed with the 6-digit code the user receives.
    """
    with _web_client() as client:
        # The login page seeds the session cookies Instagram's ajax endpoint expects
        # (``csrftoken`` plus the browser-fingerprint trio ``ig_did`` / ``mid`` /
        # ``datr``). They land in the shared cookie jar, but we forward them explicitly
        # on the POST so the handshake always carries them even if the jar is cleared.
        client.get(_WEB_LOGIN_PAGE_URL)
        csrf_token = client.cookies.get("csrftoken", "")
        seeded_cookies = {
            name: value
            for name in ("ig_did", "mid", "datr")
            if (value := client.cookies.get(name))
        }
        enc_password = f"#PWD_INSTAGRAM_BROWSER:0:{int(time.time())}:{password}"
        response = client.post(
            _WEB_LOGIN_AJAX_URL,
            data={"username": username, "enc_password": enc_password},
            headers={
                "X-CSRFToken": csrf_token,
                "Referer": _WEB_LOGIN_PAGE_URL,
                "Origin": _WEB_BASE_URL,
            },
            cookies=seeded_cookies,
        )
        # ``csrftoken`` travels in its own header and ``sessionid`` marks success; keep
        # the whole jar too so a checkpoint can be resumed later.
        sessionid = client.cookies.get("sessionid")
        cookies = {cookie.name: cookie.value for cookie in client.cookies.jar}

    try:
        payload = response.json()
    except ValueError as exc:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_login_failed",
            f"Instagram's web login returned an unreadable response. ({_exc_detail(exc)})",
        ) from exc
    return payload, sessionid, {"cookies": cookies, "csrf_token": csrf_token}


def _trigger_web_checkpoint(challenge_url: str, state: dict[str, Any]) -> str | None:
    """Open a ``checkpoint_url`` and either clear it or trigger the 6-digit code.

    Instagram does *not* push this check to an existing app session, so we follow the
    ``checkpoint_url`` ourselves: if the page auto-approves (or the GET already hands
    back a ``sessionid``) the login is done; otherwise we ask Instagram to email/text
    the code and return ``None`` to signal that the code is now pending.
    """
    url = f"{_WEB_BASE_URL}{challenge_url}"
    with _web_client(state.get("cookies")) as client:
        client.get(url)
        sessionid = client.cookies.get("sessionid")
        if sessionid:
            return sessionid
        # ``choice=1`` requests an email code, ``choice=0`` an SMS one. Either way
        # Instagram sends the code and keeps the challenge open for ``security_code``.
        client.post(
            url,
            data={"choice": "1"},
            headers=_challenge_headers(client, url, state.get("csrf_token", "")),
        )
        state["cookies"] = {cookie.name: cookie.value for cookie in client.cookies.jar}
    return None


def _save_checkpoint(username: str, challenge_url: str, state: dict[str, Any]) -> None:
    """Remember an in-flight challenge so the 6-digit code can resume it later."""
    _checkpoint_challenges[username.lower()] = {
        "challenge_url": challenge_url,
        "cookies": state.get("cookies") or {},
        "csrf_token": state.get("csrf_token", ""),
        "username": username,
        "created_at": time.time(),
    }


def _load_checkpoint(username: str) -> dict[str, Any] | None:
    """The live challenge for ``username`` (dropped once it has gone stale)."""
    record = _checkpoint_challenges.get(username.lower())
    if record is None:
        return None
    if time.time() - record.get("created_at", 0.0) > _WEB_CHALLENGE_TTL_SECONDS:
        _checkpoint_challenges.pop(username.lower(), None)
        return None
    return record


def _clear_checkpoint(username: str) -> None:
    _checkpoint_challenges.pop(username.lower(), None)


def _submit_web_checkpoint_code(record: dict[str, Any], code: str) -> str | None:
    """Post ``security_code`` to a saved challenge; return the ``sessionid`` or ``None``."""
    url = f"{_WEB_BASE_URL}{record.get('challenge_url', '')}"
    with _web_client(record.get("cookies")) as client:
        client.post(
            url,
            data={"security_code": code},
            headers=_challenge_headers(client, url, record.get("csrf_token", "")),
        )
        return client.cookies.get("sessionid")


def _web_login_fallback(
    cl: Any, username: str, password: str, verification_code: str | None = None
) -> None:
    """Log in through Instagram's web handshake when the app login endpoint is broken.

    On success the returned ``sessionid`` is fed back into ``cl`` via
    ``login_by_sessionid`` and the caller resolves the account and persists the session.
    A ``checkpoint_url`` is followed up: if it clears on its own we finish, otherwise a
    6-digit code is requested and the challenge kept for a follow-up call that supplies
    ``verification_code``.
    """
    pending = _load_checkpoint(username)
    if pending is not None and verification_code:
        sessionid = _submit_web_checkpoint_code(pending, verification_code)
        if not sessionid:
            raise api_error(
                status.HTTP_400_BAD_REQUEST,
                "instagram_checkpoint_code_invalid",
                "Instagram rejected that security code. Check the 6-digit code it sent and "
                "try again.",
            )
        _clear_checkpoint(username)
        cl.login_by_sessionid(sessionid)
        return

    payload, sessionid, state = _web_login(username, password)

    if payload.get("two_factor_required"):
        info = payload.get("two_factor_info") or {}
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_2fa_required",
            "Instagram asked for a two-factor verification code. Enter the code and try "
            f"again. (two_factor_info={json.dumps(info)})",
        )
    challenge_url = payload.get("checkpoint_url")
    if challenge_url:
        approved = _trigger_web_checkpoint(challenge_url, state)
        if approved:
            _clear_checkpoint(username)
            cl.login_by_sessionid(approved)
            return
        _save_checkpoint(username, challenge_url, state)
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_checkpoint_code_required",
            "Instagram needs a security check before this login can finish. We sent a "
            "6-digit code to your email or phone — enter it here to connect your account.",
        )
    if not payload.get("authenticated"):
        # Don't flatten every rejection into a generic bad-password: echo the raw
        # fields Instagram sent so we can tell a real credential failure apart from a
        # web-login format / CSRF / FRL-prompt response.
        raw = {
            key: payload.get(key)
            for key in ("status", "user", "message", "error_type", "frl_authorization_details")
        }
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_bad_password",
            f"Instagram rejected that username or password. (raw_response={json.dumps(raw)})",
        )
    if not sessionid:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_login_endpoint_broken",
            "Instagram's web login succeeded but did not return a session cookie. Paste "
            "your Instagram sessionid cookie into the Session Cookie field instead — that "
            "path (login_by_sessionid) skips the login endpoint that is failing.",
        )
    cl.login_by_sessionid(sessionid)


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
        ClientError,
        ClientNeedsUpgradeError,
        ClientNotFoundError,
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
    except (ClientNotFoundError, ClientError) as exc:
        # Instagram's 2026 ``accounts/login/`` endpoint can answer with a null payload
        # that instagrapi surfaces as ``ClientNotFoundError`` *after* it has already
        # stored the session. If the handshake left us a usable session, the login did
        # succeed — carry on and let ``_resolve_account`` fill in id/username.
        if "Payload returned is null" in str(exc) and _session_established(cl):
            logger.warning(
                "Instagram returned no login payload but the session was established; "
                "continuing with the captured session."
            )
        elif "Payload returned is null" in str(exc):
            # The Android Bloks login endpoint answered with nothing, so no session was
            # created. Rather than sending the user off to copy a cookie by hand,
            # complete the same login on the web and feed the resulting ``sessionid``
            # back into this client, then fall through to ``_resolve_account``.
            logger.warning(
                "Instagram's app login returned a null payload; falling back to the web "
                "login handshake."
            )
            _web_login_fallback(
                cl, username, password, (verification_code or "").strip() or None
            )
        else:
            logger.warning("Instagram credential login failed (%s).", type(exc).__name__)
            raise api_error(
                status.HTTP_400_BAD_REQUEST,
                "instagram_login_failed",
                f"Instagram login failed. ({_exc_detail(exc)})",
            ) from exc
    except Exception as exc:
        logger.warning("Instagram credential login failed (%s).", type(exc).__name__)
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "instagram_login_failed",
            f"Instagram login failed. ({_exc_detail(exc)})",
        ) from exc
    user_id, resolved_username = _resolve_account(cl, username)
    return user_id, resolved_username, cl.get_settings()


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
