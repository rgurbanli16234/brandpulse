"""Direct (private API) Instagram tests — connect-session + sync/reply routing.

Everything here is offline: the ``instagrapi`` logins and the Meta Graph calls are
stubbed, so the suite never touches Instagram.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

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
