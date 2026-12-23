"""Direct (private API) Instagram tests — connect-session + sync/reply routing.

Everything here is offline: the ``instagrapi`` logins and the Meta Graph calls are
stubbed, so the suite never touches Instagram.
"""

from __future__ import annotations

import sys
import types

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import api_error
from app.models import Mention, SocialConnection, User
from app.services import instagram, instagram_private
from app.services.instagram_sync import fetch_comments_for, send_reply_for

SETTINGS_PAYLOAD = {"cookies": {"sessionid": "abc123"}, "user_id": "42"}


def _business_id(db: Session) -> int:
    """The business id the ``auth`` fixture registered."""
    return db.scalar(select(User.business_id).where(User.email == "owner@example.com"))


# ---------- connect-session endpoint ----------


def test_connect_session_with_session_id_persists_a_private_token(
    client, db: Session, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_login(session_id: str):
        assert session_id == "the-session-id"
        return "42", "owner.account", SETTINGS_PAYLOAD

    monkeypatch.setattr(instagram_private, "login_with_session", fake_login)

    response = client.post(
        "/api/v1/social/instagram/connect-session",
        headers=auth,
        json={"session_id": "the-session-id"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["connected"] is True
    assert body["username"] == "owner.account"
    assert body["account_id"] == "42"

    connection = db.scalar(select(SocialConnection))
    assert connection is not None
    assert connection.external_account_id == "42"
    assert instagram_private.is_session_token(connection.access_token)
    assert instagram_private.decode_session(connection.access_token) == SETTINGS_PAYLOAD
    assert connection.token_expires_at is None


def test_connect_session_with_credentials_passes_the_2fa_code(
    client, db: Session, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, str | None] = {}

    def fake_login(username: str, password: str, verification_code: str | None = None):
        captured.update(username=username, password=password, code=verification_code)
        return "99", "creds.account", SETTINGS_PAYLOAD

    monkeypatch.setattr(instagram_private, "login_with_credentials", fake_login)

    response = client.post(
        "/api/v1/social/instagram/connect-session",
        headers=auth,
        json={"username": "creds.user", "password": "hunter2", "verification_code": "123456"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["username"] == "creds.account"
    assert captured == {"username": "creds.user", "password": "hunter2", "code": "123456"}

    connection = db.scalar(select(SocialConnection))
    assert connection is not None
    assert instagram_private.is_session_token(connection.access_token)


def test_connect_session_requires_some_credentials(client, auth: dict[str, str]) -> None:
    response = client.post(
        "/api/v1/social/instagram/connect-session",
        headers=auth,
        json={},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "instagram_credentials_required"


def test_connect_session_surfaces_2fa_required(
    client, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_login(username: str, password: str, verification_code: str | None = None):
        raise api_error(400, "instagram_2fa_required", "Enter the code and try again.")

    monkeypatch.setattr(instagram_private, "login_with_credentials", fake_login)

    response = client.post(
        "/api/v1/social/instagram/connect-session",
        headers=auth,
        json={"username": "u", "password": "p"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "instagram_2fa_required"


def test_connect_session_surfaces_invalid_session(
    client, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_login(session_id: str):
        raise api_error(400, "instagram_session_invalid", "Fresh session required.")

    monkeypatch.setattr(instagram_private, "login_with_session", fake_login)

    response = client.post(
        "/api/v1/social/instagram/connect-session",
        headers=auth,
        json={"session_id": "stale-session"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "instagram_session_invalid"


def test_connect_session_requires_authentication(client) -> None:
    response = client.post(
        "/api/v1/social/instagram/connect-session",
        json={"session_id": "the-session-id"},
    )
    assert response.status_code in (401, 403)


# ---------- token encoding ----------


def test_session_token_roundtrip() -> None:
    token = instagram_private.encode_session(SETTINGS_PAYLOAD)
    assert token.startswith("ig_session:")
    assert instagram_private.is_session_token(token)
    assert not instagram_private.is_session_token("meta-graph-token")
    assert not instagram_private.is_session_token(None)
    assert instagram_private.decode_session(token) == SETTINGS_PAYLOAD


# ---------- sync / reply routing ----------


def _connection(token: str, account_id: str = "42") -> SocialConnection:
    return SocialConnection(
        business_id=1,
        provider="instagram",
        access_token=token,
        external_account_id=account_id,
    )


def test_fetch_comments_routes_session_tokens_to_the_private_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict = {}

    def fake_private(settings: dict, limit_posts: int = 10):
        seen["settings"] = settings
        return [{"id": "c1", "text": "hi"}]

    def meta_boom(*args, **kwargs):
        raise AssertionError("the Meta path must not run for a session token")

    monkeypatch.setattr(instagram_private, "fetch_recent_comments", fake_private)
    monkeypatch.setattr(instagram, "fetch_comments", meta_boom)

    connection = _connection(instagram_private.encode_session(SETTINGS_PAYLOAD))
    assert fetch_comments_for(connection) == [{"id": "c1", "text": "hi"}]
    assert seen["settings"] == SETTINGS_PAYLOAD


def test_fetch_comments_uses_the_meta_graph_for_plain_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict = {}

    def fake_meta(ig_user_id: str, token: str, **kwargs):
        seen.update(ig_user_id=ig_user_id, token=token)
        return [{"id": "m1"}]

    def private_boom(*args, **kwargs):
        raise AssertionError("the private path must not run for a Meta token")

    monkeypatch.setattr(instagram, "fetch_comments", fake_meta)
    monkeypatch.setattr(instagram_private, "fetch_recent_comments", private_boom)

    connection = _connection("meta-graph-token", account_id="17841400")
    assert fetch_comments_for(connection) == [{"id": "m1"}]
    assert seen == {"ig_user_id": "17841400", "token": "meta-graph-token"}


def test_send_reply_routes_session_tokens_to_the_private_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict = {}

    def fake_private(settings: dict, media_id: str, comment_id: str, text: str):
        seen.update(settings=settings, media_id=media_id, comment_id=comment_id, text=text)
        return True

    def meta_boom(*args, **kwargs):
        raise AssertionError("the Meta path must not run for a session token")

    monkeypatch.setattr(instagram_private, "reply_to_comment", fake_private)
    monkeypatch.setattr(instagram, "send_reply", meta_boom)

    connection = _connection(instagram_private.encode_session(SETTINGS_PAYLOAD))
    mention = Mention(
        business_id=1,
        text="how much?",
        source="instagram",
        external_id="c1",
        url="https://www.instagram.com/p/ABC/",
    )
    assert send_reply_for(connection, mention, "Thanks!") is True
    assert seen["media_id"] == "https://www.instagram.com/p/ABC/"
    assert seen["comment_id"] == "c1"
    assert seen["text"] == "Thanks!"


def test_reply_endpoint_uses_the_private_api_for_session_accounts(
    client, db: Session, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    business_id = _business_id(db)
    db.add(
        SocialConnection(
            business_id=business_id,
            provider="instagram",
            access_token=instagram_private.encode_session(SETTINGS_PAYLOAD),
            external_account_id="42",
        )
    )
    mention = Mention(
        business_id=business_id,
        text="how much?",
        source="instagram",
        external_id="c1",
        url="https://www.instagram.com/p/ABC/",
    )
    db.add(mention)
    db.commit()
    db.refresh(mention)

    seen: dict = {}

    def fake_private(settings: dict, media_id: str, comment_id: str, text: str):
        seen.update(comment_id=comment_id, text=text)
        return True

    monkeypatch.setattr(instagram_private, "reply_to_comment", fake_private)

    response = client.post(
        "/api/v1/social/instagram/reply",
        headers=auth,
        json={"mention_id": mention.id, "message": "Hi there!"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["sent"] is True
    assert seen == {"comment_id": "c1", "text": "Hi there!"}


# ---------- residential proxy wiring ----------


class _FakeClient:
    """Minimal instagrapi ``Client`` stand-in that records proxy + settings calls."""

    def __init__(self) -> None:
        self.proxy: str | None = None
        self.settings: dict | None = None
        self.user_agent: str | None = None

    def set_proxy(self, proxy: str) -> None:
        self.proxy = proxy

    def set_settings(self, settings: dict) -> None:
        self.settings = settings

    def set_user_agent(self, user_agent: str = "") -> None:
        self.user_agent = user_agent


def _isolated_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read Settings straight from the environment, ignoring a developer's .env file.

    ``instagram_private`` calls ``get_settings()``; patching it with ``_env_file=None``
    keeps these tests deterministic whether or not a real ``.env`` exists.
    """
    monkeypatch.setattr(instagram_private, "get_settings", lambda: Settings(_env_file=None))


def _fake_instagrapi(monkeypatch: pytest.MonkeyPatch) -> None:
    """Register a stand-in ``instagrapi`` module in ``sys.modules``.

    ``_client`` imports ``Client`` lazily, so the private-API dependency is optional.
    Injecting the module keeps these tests runnable without ``instagrapi`` installed.
    """
    module = types.ModuleType("instagrapi")
    module.Client = _FakeClient
    monkeypatch.setitem(sys.modules, "instagrapi", module)


def test_client_sets_proxy_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_instagrapi(monkeypatch)
    monkeypatch.setenv("INSTAGRAM_PROXY_URL", "http://user:pass@proxy.example:8888")
    _isolated_settings(monkeypatch)

    client = instagram_private._client()
    assert client.proxy == "http://user:pass@proxy.example:8888"


def test_client_skips_proxy_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_instagrapi(monkeypatch)
    monkeypatch.delenv("INSTAGRAM_PROXY_URL", raising=False)
    _isolated_settings(monkeypatch)

    client = instagram_private._client()
    assert client.proxy is None


def test_restore_applies_proxy_to_restored_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_instagrapi(monkeypatch)
    monkeypatch.setenv("INSTAGRAM_PROXY_URL", "socks5://user:pass@proxy.example:1080")
    _isolated_settings(monkeypatch)

    client = instagram_private._restore(SETTINGS_PAYLOAD)
    assert client.proxy == "socks5://user:pass@proxy.example:1080"
    assert client.settings == SETTINGS_PAYLOAD


# ---------- device settings + exact login error detail ----------


def test_client_applies_modern_device_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fresh client is seeded with the pinned Android fingerprint before login."""
    _fake_instagrapi(monkeypatch)
    monkeypatch.delenv("INSTAGRAM_PROXY_URL", raising=False)
    _isolated_settings(monkeypatch)

    client = instagram_private._client()
    assert client.settings is not None
    assert client.settings["locale"] == "en_US"
    device = client.settings["device_settings"]
    assert device["model"] == "Pixel 8 Pro"
    assert device["manufacturer"] == "Google/google"
    assert device["android_version"] == 35
    # The pinned app profile must be a current release, not instagrapi's older
    # bundled default — a stale version makes Instagram reject the login.
    assert device["app_version"] == "465.0.0.48.92"
    assert device["version_code"] == "748291045"
    assert device["bloks_versioning_id"]
    # The user agent is set explicitly after ``set_settings`` so instagrapi cannot
    # overwrite it with the version it knows about.
    assert client.user_agent == (
        "Instagram 465.0.0.48.92 Android (35/15; 480dpi; 1344x2992; Google/google; "
        "Pixel 8 Pro; husky; husky; en_US; 748291045)"
    )


def _fake_exceptions() -> types.ModuleType:
    """A stand-in ``instagrapi.exceptions`` carrying the classes the service imports."""
    module = types.ModuleType("instagrapi.exceptions")
    for name in (
        "BadPassword",
        "ChallengeRequired",
        "ClientNeedsUpgradeError",
        "PleaseWaitFewMinutes",
        "TwoFactorRequired",
    ):
        setattr(module, name, type(name, (Exception,), {}))
    # ``ClientNotFoundError`` is a ``ClientError`` in instagrapi; keep that
    # hierarchy so the tolerant account lookup is exercised via its parent class.
    client_error = type("ClientError", (Exception,), {})
    module.ClientError = client_error
    module.ClientNotFoundError = type("ClientNotFoundError", (client_error,), {})
    return module


def _fake_instagrapi_raising(
    monkeypatch: pytest.MonkeyPatch, exceptions_mod: types.ModuleType, exc: BaseException
) -> None:
    """Register a fake ``instagrapi`` whose ``Client.login`` raises ``exc``."""

    class _RaisingClient:
        def __init__(self) -> None:
            self.proxy: str | None = None
            self.settings: dict | None = None
            self.user_agent: str | None = None

        def set_proxy(self, proxy: str) -> None:
            self.proxy = proxy

        def set_settings(self, settings: dict) -> None:
            self.settings = settings

        def set_user_agent(self, user_agent: str = "") -> None:
            self.user_agent = user_agent

        def login(self, username: str, password: str, verification_code: str = "") -> None:
            raise exc

    module = types.ModuleType("instagrapi")
    module.Client = _RaisingClient
    module.exceptions = exceptions_mod
    monkeypatch.setitem(sys.modules, "instagrapi", module)
    monkeypatch.setitem(sys.modules, "instagrapi.exceptions", exceptions_mod)


@pytest.mark.parametrize(
    ("exc_name", "expected_code"),
    [
        ("TwoFactorRequired", "instagram_2fa_required"),
        ("ChallengeRequired", "instagram_challenge_required"),
        ("ClientNeedsUpgradeError", "instagram_client_outdated"),
        ("PleaseWaitFewMinutes", "instagram_login_failed"),
        ("BadPassword", "instagram_login_failed"),
    ],
)
def test_login_with_credentials_maps_typed_errors(
    monkeypatch: pytest.MonkeyPatch, exc_name: str, expected_code: str
) -> None:
    """Each typed login failure keeps its code and carries the class name + message."""
    exceptions_mod = _fake_exceptions()
    exc = getattr(exceptions_mod, exc_name)("raw-detail")
    _fake_instagrapi_raising(monkeypatch, exceptions_mod, exc)
    _isolated_settings(monkeypatch)

    with pytest.raises(HTTPException) as excinfo:
        instagram_private.login_with_credentials("user", "pw")

    detail = excinfo.value.detail
    assert detail["code"] == expected_code
    assert f"{exc_name}: raw-detail" in detail["message"]


def test_login_with_credentials_reports_generic_exception_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unexpected failure still surfaces the exact class name and raw message."""
    exceptions_mod = _fake_exceptions()
    _fake_instagrapi_raising(monkeypatch, exceptions_mod, RuntimeError("boom"))
    _isolated_settings(monkeypatch)

    with pytest.raises(HTTPException) as excinfo:
        instagram_private.login_with_credentials("user", "pw")

    detail = excinfo.value.detail
    assert detail["code"] == "instagram_login_failed"
    assert "RuntimeError: boom" in detail["message"]


# ---------- tolerant account lookup after a successful login ----------


class _AccountInfoNullClient:
    """A client whose login succeeds but whose profile lookup returns no payload.

    Mirrors Instagram answering a *successful* login with
    ``ClientNotFoundError: Payload returned is null``. The session cookies are still
    valid, so the login helpers must fall back to the id baked into the session
    (``user_id`` / ``ds_user_id``) rather than throwing the session away.
    """

    def __init__(self, exc_type: type[BaseException], user_id: int, username: str) -> None:
        self.proxy: str | None = None
        self.settings: dict | None = None
        self.user_agent: str | None = None
        self.username = username
        self._user_id = user_id
        self._exc_type = exc_type

    def set_proxy(self, proxy: str) -> None:
        self.proxy = proxy

    def set_settings(self, settings: dict) -> None:
        self.settings = settings

    def set_user_agent(self, user_agent: str = "") -> None:
        self.user_agent = user_agent

    def login(self, username: str, password: str, verification_code: str = "") -> bool:
        return True

    def login_by_sessionid(self, session_id: str) -> bool:
        return True

    @property
    def user_id(self) -> int:
        return self._user_id

    def account_info(self) -> None:
        raise self._exc_type("Payload returned is null")

    def get_settings(self) -> dict:
        return {"cookies": {"ds_user_id": str(self._user_id)}, "user_id": str(self._user_id)}


def _fake_instagrapi_account_null(
    monkeypatch: pytest.MonkeyPatch,
    exceptions_mod: types.ModuleType,
    *,
    user_id: int = 4200000000,
    username: str = "session.name",
) -> None:
    """Register a fake ``instagrapi`` whose login works but ``account_info`` is null."""

    class _Client(_AccountInfoNullClient):
        def __init__(self) -> None:
            super().__init__(exceptions_mod.ClientNotFoundError, user_id, username)

    module = types.ModuleType("instagrapi")
    module.Client = _Client
    module.exceptions = exceptions_mod
    monkeypatch.setitem(sys.modules, "instagrapi", module)
    monkeypatch.setitem(sys.modules, "instagrapi.exceptions", exceptions_mod)


def test_login_with_credentials_falls_back_when_account_info_is_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A null profile payload no longer fails the login; the session still saves."""
    _fake_instagrapi_account_null(monkeypatch, _fake_exceptions(), user_id=4200000042)
    _isolated_settings(monkeypatch)

    user_id, username, settings = instagram_private.login_with_credentials("submitted.user", "pw")

    assert user_id == "4200000042"
    assert username == "submitted.user"
    assert settings["user_id"] == "4200000042"


def test_login_with_session_falls_back_when_account_info_is_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The session id path keeps the id from ``ds_user_id`` and the known username."""
    _fake_instagrapi_account_null(
        monkeypatch, _fake_exceptions(), user_id=4200000077, username="session.name"
    )
    _isolated_settings(monkeypatch)

    user_id, username, settings = instagram_private.login_with_session("x" * 40)

    assert user_id == "4200000077"
    assert username == "session.name"
    assert settings["cookies"]["ds_user_id"] == "4200000077"


# ---------- null payload raised by cl.login() itself ----------

_NULL_PAYLOAD_MESSAGE = "Payload returned is null. A server error field_exception occured."


class _NullLoginClient:
    """A client whose ``login()`` raises the 2026 null-payload error.

    Instagram's ``accounts/login/`` endpoint returns a null payload that instagrapi
    surfaces as ``ClientNotFoundError`` — sometimes *after* it has already stored the
    session. ``established`` models that: when true, ``user_id`` / the ``sessionid``
    cookie are populated and the login helpers must treat the login as a success.
    """

    def __init__(self, exc_type: type[BaseException], user_id: int, *, established: bool) -> None:
        self.proxy: str | None = None
        self.settings: dict | None = None
        self.user_agent: str | None = None
        self.username = "session.name"
        self._exc_type = exc_type
        self._user_id = user_id
        self._established = established

    def set_proxy(self, proxy: str) -> None:
        self.proxy = proxy

    def set_settings(self, settings: dict) -> None:
        self.settings = settings

    def set_user_agent(self, user_agent: str = "") -> None:
        self.user_agent = user_agent

    def login(self, username: str, password: str, verification_code: str = "") -> None:
        raise self._exc_type(_NULL_PAYLOAD_MESSAGE)

    @property
    def user_id(self) -> int | None:
        return self._user_id if self._established else None

    @property
    def cookie_dict(self) -> dict:
        return {"sessionid": "cookie-session"} if self._established else {}

    @property
    def authorization_data(self) -> dict:
        return {}

    def account_info(self) -> None:
        raise self._exc_type(_NULL_PAYLOAD_MESSAGE)

    def get_settings(self) -> dict:
        return {"cookies": {"ds_user_id": str(self._user_id)}, "user_id": str(self._user_id)}


def _fake_instagrapi_null_login(
    monkeypatch: pytest.MonkeyPatch,
    exceptions_mod: types.ModuleType,
    *,
    established: bool,
    user_id: int = 4300000000,
) -> None:
    """Register a fake ``instagrapi`` whose ``login`` raises the null-payload error."""

    class _Client(_NullLoginClient):
        def __init__(self) -> None:
            super().__init__(exceptions_mod.ClientNotFoundError, user_id, established=established)

    module = types.ModuleType("instagrapi")
    module.Client = _Client
    module.exceptions = exceptions_mod
    monkeypatch.setitem(sys.modules, "instagrapi", module)
    monkeypatch.setitem(sys.modules, "instagrapi.exceptions", exceptions_mod)


def test_login_with_credentials_treats_null_payload_as_success_when_session_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A null login payload with a live session proceeds instead of failing."""
    _fake_instagrapi_null_login(
        monkeypatch, _fake_exceptions(), established=True, user_id=4300000042
    )
    _isolated_settings(monkeypatch)

    user_id, username, settings = instagram_private.login_with_credentials("submitted.user", "pw")

    assert user_id == "4300000042"
    assert username == "submitted.user"
    assert settings["user_id"] == "4300000042"


def test_login_with_credentials_reports_broken_endpoint_when_no_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When even the web fallback yields no session, the user is told to paste a cookie."""
    _fake_instagrapi_web_fallback(monkeypatch, _fake_exceptions())
    _stub_web_login(monkeypatch, {"authenticated": True}, None)
    _isolated_settings(monkeypatch)

    with pytest.raises(HTTPException) as excinfo:
        instagram_private.login_with_credentials("submitted.user", "pw")

    assert excinfo.value.status_code == 400
    detail = excinfo.value.detail
    assert detail["code"] == "instagram_login_endpoint_broken"
    assert "sessionid" in detail["message"]
    assert "Session Cookie" in detail["message"]


# ---------- web-login fallback when cl.login() returns a null payload ----------


class _WebFallbackClient:
    """A client whose app login fails null but accepts a web ``sessionid``.

    Mirrors the fallback path: ``login`` raises the 2026 null-payload error with no
    session, so the service drives Instagram's browser handshake and feeds the
    resulting ``sessionid`` into ``login_by_sessionid``. Once that id is set the
    account resolves through ``account_info`` as it would after a normal login.
    """

    def __init__(
        self, exc_type: type[BaseException], account_pk: int, account_username: str
    ) -> None:
        self.proxy: str | None = None
        self.settings: dict | None = None
        self.user_agent: str | None = None
        self.username = ""
        self.session_id: str | None = None
        self.by_sessionid_calls: list[str] = []
        self._exc_type = exc_type
        self._account_pk = account_pk
        self._account_username = account_username

    def set_proxy(self, proxy: str) -> None:
        self.proxy = proxy

    def set_settings(self, settings: dict) -> None:
        self.settings = settings

    def set_user_agent(self, user_agent: str = "") -> None:
        self.user_agent = user_agent

    def login(self, username: str, password: str, verification_code: str = "") -> None:
        raise self._exc_type(_NULL_PAYLOAD_MESSAGE)

    @property
    def user_id(self) -> int | None:
        return None

    @property
    def cookie_dict(self) -> dict:
        return {}

    @property
    def authorization_data(self) -> dict:
        return {}

    def login_by_sessionid(self, session_id: str) -> bool:
        self.session_id = session_id
        self.by_sessionid_calls.append(session_id)
        return True

    def account_info(self) -> types.SimpleNamespace:
        return types.SimpleNamespace(pk=self._account_pk, username=self._account_username)

    def get_settings(self) -> dict:
        return {
            "cookies": {"sessionid": self.session_id},
            "user_id": str(self._account_pk),
        }


def _fake_instagrapi_web_fallback(
    monkeypatch: pytest.MonkeyPatch,
    exceptions_mod: types.ModuleType,
    *,
    account_pk: int = 4400000042,
    account_username: str = "web.name",
) -> list[_WebFallbackClient]:
    """Register a fake ``instagrapi`` for the web fallback; return the clients created."""
    created: list[_WebFallbackClient] = []

    class _Client(_WebFallbackClient):
        def __init__(self) -> None:
            super().__init__(exceptions_mod.ClientNotFoundError, account_pk, account_username)
            created.append(self)

    module = types.ModuleType("instagrapi")
    module.Client = _Client
    module.exceptions = exceptions_mod
    monkeypatch.setitem(sys.modules, "instagrapi", module)
    monkeypatch.setitem(sys.modules, "instagrapi.exceptions", exceptions_mod)
    return created


def _stub_web_login(
    monkeypatch: pytest.MonkeyPatch,
    payload: dict,
    sessionid: str | None,
    *,
    cookies: dict | None = None,
    csrf_token: str = "csrf-token",
) -> None:
    """Patch ``_web_login`` with a canned ``(payload, sessionid, state)`` response."""
    state = {"cookies": cookies or {"csrftoken": csrf_token}, "csrf_token": csrf_token}
    monkeypatch.setattr(
        instagram_private, "_web_login", lambda username, password: (payload, sessionid, state)
    )


def _stub_trigger_checkpoint(monkeypatch: pytest.MonkeyPatch, sessionid: str | None) -> None:
    """Patch ``_trigger_web_checkpoint``: a sessionid means the challenge auto-cleared."""
    monkeypatch.setattr(
        instagram_private, "_trigger_web_checkpoint", lambda url, state: sessionid
    )


def _stub_submit_checkpoint(monkeypatch: pytest.MonkeyPatch, sessionid: str | None) -> None:
    """Patch ``_submit_web_checkpoint_code`` with a canned sessionid (None = rejected)."""
    monkeypatch.setattr(
        instagram_private, "_submit_web_checkpoint_code", lambda record, code: sessionid
    )


def test_login_with_credentials_falls_back_to_web_login(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A null app-login payload drives the browser handshake and a session login."""
    created = _fake_instagrapi_web_fallback(monkeypatch, _fake_exceptions())
    _stub_web_login(monkeypatch, {"authenticated": True}, "web-sessionid")
    _isolated_settings(monkeypatch)

    user_id, username, settings = instagram_private.login_with_credentials("submitted.user", "pw")

    assert created[0].by_sessionid_calls == ["web-sessionid"]
    assert user_id == "4400000042"
    assert username == "web.name"
    assert settings["cookies"]["sessionid"] == "web-sessionid"


def test_login_with_credentials_web_login_wrong_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rejected web login is reported as a bad password, with the raw response echoed."""
    _fake_instagrapi_web_fallback(monkeypatch, _fake_exceptions())
    _stub_web_login(
        monkeypatch,
        {
            "authenticated": False,
            "status": "ok",
            "user": True,
            "message": "The password you entered is incorrect.",
            "error_type": "bad_password",
        },
        None,
    )
    _isolated_settings(monkeypatch)

    with pytest.raises(HTTPException) as excinfo:
        instagram_private.login_with_credentials("submitted.user", "wrong")

    assert excinfo.value.status_code == 400
    detail = excinfo.value.detail
    assert detail["code"] == "instagram_bad_password"
    # The raw Instagram fields are echoed so a credential failure is distinguishable
    # from a web-login format / CSRF / FRL-prompt response.
    assert "raw_response=" in detail["message"]
    assert '"message": "The password you entered is incorrect."' in detail["message"]
    assert '"error_type": "bad_password"' in detail["message"]


def test_login_with_credentials_web_login_two_factor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 2FA challenge from the web login surfaces as ``instagram_2fa_required``."""
    _fake_instagrapi_web_fallback(monkeypatch, _fake_exceptions())
    _stub_web_login(
        monkeypatch,
        {"two_factor_required": True, "two_factor_info": {"obfuscated_phone_number": "+1 ***"}},
        None,
    )
    _isolated_settings(monkeypatch)

    with pytest.raises(HTTPException) as excinfo:
        instagram_private.login_with_credentials("submitted.user", "pw")

    detail = excinfo.value.detail
    assert detail["code"] == "instagram_2fa_required"
    assert "obfuscated_phone_number" in detail["message"]


def test_login_with_credentials_web_login_checkpoint_requires_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A checkpoint that does not auto-clear asks the user for the 6-digit code."""
    challenges: dict = {}
    monkeypatch.setattr(instagram_private, "_checkpoint_challenges", challenges)
    _fake_instagrapi_web_fallback(monkeypatch, _fake_exceptions())
    _stub_web_login(monkeypatch, {"checkpoint_url": "/challenge/"}, None)
    _stub_trigger_checkpoint(monkeypatch, None)
    _isolated_settings(monkeypatch)

    with pytest.raises(HTTPException) as excinfo:
        instagram_private.login_with_credentials("submitted.user", "pw")

    detail = excinfo.value.detail
    assert detail["code"] == "instagram_checkpoint_code_required"
    assert "6-digit" in detail["message"]
    # The challenge is remembered so the follow-up call can resume it with the code.
    assert "submitted.user" in challenges
    assert challenges["submitted.user"]["challenge_url"] == "/challenge/"


def test_login_with_credentials_web_login_checkpoint_auto_approved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A checkpoint that already hands back a sessionid finishes the login directly."""
    monkeypatch.setattr(instagram_private, "_checkpoint_challenges", {})
    created = _fake_instagrapi_web_fallback(monkeypatch, _fake_exceptions())
    _stub_web_login(monkeypatch, {"checkpoint_url": "/challenge/"}, None)
    _stub_trigger_checkpoint(monkeypatch, "checkpoint-sessionid")
    _isolated_settings(monkeypatch)

    user_id, _username, _settings = instagram_private.login_with_credentials("submitted.user", "pw")

    assert created[0].by_sessionid_calls == ["checkpoint-sessionid"]
    assert user_id == "4400000042"


def test_login_with_credentials_web_login_checkpoint_code_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Submitting the 6-digit code to a saved challenge finishes the login."""
    challenges: dict = {}
    monkeypatch.setattr(instagram_private, "_checkpoint_challenges", challenges)
    instagram_private._save_checkpoint(
        "submitted.user", "/challenge/", {"cookies": {"csrftoken": "c"}, "csrf_token": "c"}
    )
    created = _fake_instagrapi_web_fallback(monkeypatch, _fake_exceptions())
    _stub_submit_checkpoint(monkeypatch, "resumed-sessionid")
    _isolated_settings(monkeypatch)

    user_id, _username, _settings = instagram_private.login_with_credentials(
        "submitted.user", "pw", verification_code="123456"
    )

    assert created[0].by_sessionid_calls == ["resumed-sessionid"]
    assert user_id == "4400000042"
    # The challenge is cleared once it has been consumed.
    assert "submitted.user" not in challenges


def test_login_with_credentials_web_login_checkpoint_code_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rejected 6-digit code is reported so the user can retry it."""
    monkeypatch.setattr(instagram_private, "_checkpoint_challenges", {})
    instagram_private._save_checkpoint(
        "submitted.user", "/challenge/", {"cookies": {}, "csrf_token": ""}
    )
    _fake_instagrapi_web_fallback(monkeypatch, _fake_exceptions())
    _stub_submit_checkpoint(monkeypatch, None)
    _isolated_settings(monkeypatch)

    with pytest.raises(HTTPException) as excinfo:
        instagram_private.login_with_credentials(
            "submitted.user", "pw", verification_code="000000"
        )

    assert excinfo.value.detail["code"] == "instagram_checkpoint_code_invalid"

